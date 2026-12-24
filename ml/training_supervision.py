"""Bounded sequential supervised execution controller for Phase 8 (P8-A16-01, P8-A17-03, P8-A17-04).

Enforces independent monotonic wall-clock per-model and cumulative deadlines using
strictly allowlisted static subprocess worker operations, drains stdout/stderr pipes
with bounded memory, records honest scope-aware fit telemetry, and reconciles only
confirmed-stopped reservations owned by the failing/timed-out worker execution.

Platform note:
Uses `subprocess.Popen` (`shell=False`, controlled env/cwd, with Windows
`CREATE_NEW_PROCESS_GROUP` and `taskkill /T /F /PID` best-effort fallback) and confirms
direct worker exit via `proc.poll() is not None`. Does not claim OS-container
isolation or full arbitrary descendant-tree containment beyond local subprocess control.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    GENUINE_LEDGER_SCOPE,
    ORIGINAL_ASSIGNMENT_CEILING,
    load_assignment_ledger,
    load_simulation_ledger,
    predictive_fit_tripwire,
    reconcile_interrupted_reservations,
    reconcile_simulated_interrupted_reservations,
)
from ml.training_validation import (
    APPROVED_M1_A20_ACTUAL_AUTH_REFERENCE,
    STAGE8E_MAX_CUMULATIVE_SECONDS,
    STAGE8E_MAX_RUN_SECONDS,
    TRAINING_AUTHORIZATION_MODE_ACTUAL,
    TrainingErrorCode,
    TrainingPipelineError,
    ResearchTrainingExecutionContext,
    validate_training_authorization,
)

# Original approved historical resource constraints
APPROVED_CPU_ONLY: bool = True
APPROVED_SEQUENTIAL_MODELS: bool = True
APPROVED_MAX_SYNTHETIC_PATIENTS: int = 100
APPROVED_MAX_SYNTHETIC_ROWS: int = 300
APPROVED_MAX_LANDMARKS_PER_PATIENT: int = 3
APPROVED_GROUPED_FOLDS_PER_MODEL: int = 5
APPROVED_PER_MODEL_TIMEOUT_SECONDS: float = 600.0
APPROVED_CUMULATIVE_CAMPAIGN_SECONDS: float = 1800.0
APPROVED_MAX_RETRIES: int = 0
APPROVED_THREAD_COUNTS_BY_MODEL: dict[str, int | None] = {
    "logistic_regression": None,
    "random_forest": 1,
    "xgboost": 1,
}

# Proposed inactive future constraints (NOT_AUTHORIZED)
PROPOSED_MAX_ADDITIONAL_PREDICTIVE_ATTEMPTS: int = 15
PROPOSED_CUMULATIVE_CEILING_INACTIVE: int = 62
PROPOSED_INACTIVE_PER_FIT_TIMEOUT_SECONDS: float = 60.0

WORKER_KIND_GENUINE_PREDICTIVE = "GENUINE_PREDICTIVE"
WORKER_KIND_NONFITTING_TEST = "NONFITTING_SLEEP_OR_EXIT_TEST"

WORKER_OP_IMMEDIATE_EXIT = "immediate_exit"
WORKER_OP_BOUNDED_SLEEP = "bounded_sleep"
WORKER_OP_CONTROLLED_FAILURE = "controlled_failure"
WORKER_OP_CONTROLLED_OUTPUT = "controlled_output"
WORKER_OP_SIMULATED_RESERVE_AND_WAIT = "simulated_reserve_and_wait"
FUTURE_GENUINE_WORKER_OP = "genuine_predictive_fit"

ALLOWED_NONFITTING_WORKER_OPERATIONS: frozenset[str] = frozenset(
    {
        WORKER_OP_IMMEDIATE_EXIT,
        WORKER_OP_BOUNDED_SLEEP,
        WORKER_OP_CONTROLLED_FAILURE,
        WORKER_OP_CONTROLLED_OUTPUT,
        WORKER_OP_SIMULATED_RESERVE_AND_WAIT,
    }
)
ALLOWED_SUPERVISED_MODEL_TYPES: frozenset[str] = frozenset({"logistic_regression", "random_forest", "xgboost"})
ALLOWED_PHASE9_BASELINE_TYPES: frozenset[str] = frozenset({"dummy_prior", "egfr_only_logistic_regression"})
PHASE9_MAX_PER_BASELINE_SECONDS: float = 1200.0
PHASE9_MAX_CUMULATIVE_CAMPAIGN_SECONDS: float = 2400.0
WORKER_KIND_PHASE9_BASELINE = "GENUINE_PHASE9_BASELINE"
PHASE9_BASELINE_WORKER_OP = "genuine_phase9_baseline_fit"
ALLOWED_OUTPUT_STREAMS: frozenset[str] = frozenset({"stdout", "stderr", "both"})

MAX_RETAINED_STREAM_BYTES: int = 4096
MAX_CONTROLLED_OUTPUT_BYTES: int = 2_000_000
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_REPO_ROOT: Path = Path(__file__).resolve().parent.parent
_NONFITTING_WORKER_PATH: Path = _REPO_ROOT / "ml" / "nonfitting_worker.py"
_PREDICTIVE_IMPORT_NAMES: frozenset[str] = frozenset(
    {
        "sklearn",
        "xgboost",
        "LogisticRegression",
        "RandomForestClassifier",
        "XGBClassifier",
    }
)


def describe_resource_enforcement_specification() -> dict[str, Any]:
    """Explicitly distinguish enforced deadlines, cooperative checks, post-execution measurements & inactive proposals."""
    return {
        "approved_constraints_preserved": {
            "cpu_only": APPROVED_CPU_ONLY,
            "sequential_model_execution": APPROVED_SEQUENTIAL_MODELS,
            "max_synthetic_patient_groups": APPROVED_MAX_SYNTHETIC_PATIENTS,
            "max_synthetic_rows": APPROVED_MAX_SYNTHETIC_ROWS,
            "max_landmarks_per_patient": APPROVED_MAX_LANDMARKS_PER_PATIENT,
            "grouped_folds_per_model": APPROVED_GROUPED_FOLDS_PER_MODEL,
            "per_model_execution_timeout_seconds": APPROVED_PER_MODEL_TIMEOUT_SECONDS,
            "cumulative_verification_timeout_seconds": APPROVED_CUMULATIVE_CAMPAIGN_SECONDS,
            "max_retries": APPROVED_MAX_RETRIES,
            "estimator_thread_counts": dict(APPROVED_THREAD_COUNTS_BY_MODEL),
        },
        "proposed_inactive_limits_requiring_approval": {
            "max_additional_predictive_attempts": PROPOSED_MAX_ADDITIONAL_PREDICTIVE_ATTEMPTS,
            "proposed_cumulative_ceiling": PROPOSED_CUMULATIVE_CEILING_INACTIVE,
            "optional_per_fit_timeout_seconds": PROPOSED_INACTIVE_PER_FIT_TIMEOUT_SECONDS,
            "active": False,
        },
        "enforcement_classification": {
            "enforced_deadlines": [
                "SupervisedExecutionController subprocess monotonic per-model deadline (<= 600s)",
                "SupervisedExecutionController subprocess monotonic cumulative campaign deadline (<= 1800s)",
            ],
            "cooperative_checks": [
                "In-worker time.perf_counter() fold-loop check inside execute_grouped_training_folds",
            ],
            "post_execution_measurements": [
                "duration_seconds and per-worker elapsed_seconds recorded on completion/termination",
            ],
            "proposed_but_inactive": [
                "60.0s optional per-fit timeout",
                "15 additional predictive fits / ceiling 62",
            ],
        },
    }


def inspect_allowlisted_worker_source_safety() -> dict[str, Any]:
    """Verify static allowlisted worker entrypoint contains zero predictive estimator imports or eval/exec calls."""
    raw_bytes = _NONFITTING_WORKER_PATH.read_bytes()
    source_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    tree = ast.parse(raw_bytes.decode("utf-8"), filename=str(_NONFITTING_WORKER_PATH))
    found_predictive: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in _PREDICTIVE_IMPORT_NAMES or alias.name in _PREDICTIVE_IMPORT_NAMES:
                    found_predictive.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root = mod.split(".")[0]
            if root in _PREDICTIVE_IMPORT_NAMES or mod in _PREDICTIVE_IMPORT_NAMES:
                found_predictive.append(mod)
            for alias in node.names:
                if alias.name in _PREDICTIVE_IMPORT_NAMES:
                    found_predictive.append(f"{mod}.{alias.name}")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"eval", "exec"}:
            found_predictive.append(f"dynamic:{node.func.id}")
    return {
        "worker_module": "ml.nonfitting_worker",
        "worker_file": "ml/nonfitting_worker.py",
        "source_sha256": source_sha256,
        "contains_predictive_estimator_code": bool(found_predictive),
        "predictive_imports_found": sorted(set(found_predictive)),
    }


@dataclass(frozen=True)
class SupervisedWorkerSpec:
    """Strictly allowlisted sequential worker specification (no arbitrary command tuples or code strings)."""

    worker_id: str
    model_type: str
    worker_kind: str
    operation: str
    sleep_seconds: float = 0.0
    exit_code: int = 0
    output_bytes: int = 0
    output_stream: str = "stdout"
    execution_id: str | None = None
    reservation_id: str | None = None
    fold_id: int = 0
    campaign_id: str = "cmp_m1a18_syn"
    trial_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.worker_id, str) or not _SAFE_ID_RE.fullmatch(self.worker_id):
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Invalid supervised worker_id.",
                stage="authorization",
            )
        if self.worker_kind not in {WORKER_KIND_GENUINE_PREDICTIVE, WORKER_KIND_NONFITTING_TEST, WORKER_KIND_PHASE9_BASELINE}:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Unsupported supervised worker_kind.",
                stage="authorization",
            )
        if self.worker_kind == WORKER_KIND_PHASE9_BASELINE:
            if self.model_type not in ALLOWED_PHASE9_BASELINE_TYPES:
                raise TrainingPipelineError(
                    TrainingErrorCode.INVALID_TRAINING_REQUEST,
                    "Phase 9 baseline worker permits only dummy_prior or egfr_only_logistic_regression.",
                    stage="authorization",
                )
            if self.operation != PHASE9_BASELINE_WORKER_OP:
                raise TrainingPipelineError(
                    TrainingErrorCode.INVALID_TRAINING_REQUEST,
                    "GENUINE_PHASE9_BASELINE worker requires reserved baseline operation name.",
                    stage="authorization",
                )
            if not isinstance(self.trial_id, str) or not _SAFE_ID_RE.fullmatch(self.trial_id):
                raise TrainingPipelineError(
                    TrainingErrorCode.INVALID_TRAINING_REQUEST,
                    "GENUINE_PHASE9_BASELINE worker requires valid trial_id.",
                    stage="authorization",
                )
            return
        if self.model_type not in ALLOWED_SUPERVISED_MODEL_TYPES:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Unsupported model_type in SupervisedWorkerSpec.",
                stage="authorization",
            )
        if self.worker_kind == WORKER_KIND_GENUINE_PREDICTIVE:
            if self.operation != FUTURE_GENUINE_WORKER_OP:
                raise TrainingPipelineError(
                    TrainingErrorCode.INVALID_TRAINING_REQUEST,
                    "GENUINE_PREDICTIVE worker requires reserved genuine operation name.",
                    stage="authorization",
                )
            if not isinstance(self.campaign_id, str) or not _SAFE_ID_RE.fullmatch(self.campaign_id):
                raise TrainingPipelineError(
                    TrainingErrorCode.INVALID_TRAINING_REQUEST,
                    "GENUINE_PREDICTIVE worker requires valid campaign_id.",
                    stage="authorization",
                )
            if self.trial_id is not None and (not isinstance(self.trial_id, str) or not _SAFE_ID_RE.fullmatch(self.trial_id)):
                raise TrainingPipelineError(
                    TrainingErrorCode.INVALID_TRAINING_REQUEST,
                    "GENUINE_PREDICTIVE worker requires valid trial_id.",
                    stage="authorization",
                )
            if self.execution_id is not None and (not isinstance(self.execution_id, str) or not _SAFE_ID_RE.fullmatch(self.execution_id)):
                raise TrainingPipelineError(
                    TrainingErrorCode.INVALID_TRAINING_REQUEST,
                    "GENUINE_PREDICTIVE worker requires valid execution_id.",
                    stage="authorization",
                )
            return

        if self.operation not in ALLOWED_NONFITTING_WORKER_OPERATIONS:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Non-fitting worker operation is not in the explicit allowlist.",
                stage="authorization",
            )
        if (
            isinstance(self.sleep_seconds, bool)
            or not isinstance(self.sleep_seconds, (int, float))
            or not (0.0 <= float(self.sleep_seconds) <= 60.0)
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Invalid sleep_seconds parameter for allowlisted worker.",
                stage="authorization",
            )
        if isinstance(self.exit_code, bool) or not isinstance(self.exit_code, int) or not (0 <= self.exit_code <= 125):
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Invalid exit_code parameter for allowlisted worker.",
                stage="authorization",
            )
        if (
            isinstance(self.output_bytes, bool)
            or not isinstance(self.output_bytes, int)
            or not (0 <= self.output_bytes <= MAX_CONTROLLED_OUTPUT_BYTES)
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Invalid output_bytes parameter for allowlisted worker.",
                stage="authorization",
            )
        if self.output_stream not in ALLOWED_OUTPUT_STREAMS:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Invalid output_stream parameter for allowlisted worker.",
                stage="authorization",
            )
        if self.operation == WORKER_OP_CONTROLLED_FAILURE and self.exit_code == 0:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "controlled_failure requires non-zero exit_code.",
                stage="authorization",
            )
        if self.operation == WORKER_OP_CONTROLLED_OUTPUT and self.output_bytes <= 0:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "controlled_output requires positive output_bytes.",
                stage="authorization",
            )
        if self.operation == WORKER_OP_SIMULATED_RESERVE_AND_WAIT:
            if (
                not isinstance(self.execution_id, str)
                or not _SAFE_ID_RE.fullmatch(self.execution_id)
                or not isinstance(self.reservation_id, str)
                or not _SAFE_ID_RE.fullmatch(self.reservation_id)
                or isinstance(self.fold_id, bool)
                or not isinstance(self.fold_id, int)
                or not (0 <= self.fold_id < 5)
            ):
                raise TrainingPipelineError(
                    TrainingErrorCode.INVALID_TRAINING_REQUEST,
                    "simulated_reserve_and_wait requires valid execution_id, reservation_id, and fold_id.",
                    stage="authorization",
                )


@dataclass(frozen=True)
class SupervisedCampaignConfig:
    """Validated bounded supervision limits (default <=600s/1800s; Stage 8E actual mode <=1200s/3600s, 0 retries)."""

    per_model_timeout_seconds: float = APPROVED_PER_MODEL_TIMEOUT_SECONDS
    cumulative_timeout_seconds: float = APPROVED_CUMULATIVE_CAMPAIGN_SECONDS
    cpu_only: bool = APPROVED_CPU_ONLY
    sequential_models: bool = APPROVED_SEQUENTIAL_MODELS
    max_retries: int = APPROVED_MAX_RETRIES
    poll_interval_seconds: float = 0.02
    simulation_only_test_mode: bool = False
    stage8e_actual_mode: bool = False
    phase9_baseline_mode: bool = False

    def __post_init__(self) -> None:
        if self.phase9_baseline_mode:
            max_per_model = PHASE9_MAX_PER_BASELINE_SECONDS
            max_cumulative = PHASE9_MAX_CUMULATIVE_CAMPAIGN_SECONDS
        elif self.stage8e_actual_mode:
            max_per_model = STAGE8E_MAX_RUN_SECONDS
            max_cumulative = STAGE8E_MAX_CUMULATIVE_SECONDS
        else:
            max_per_model = APPROVED_PER_MODEL_TIMEOUT_SECONDS
            max_cumulative = APPROVED_CUMULATIVE_CAMPAIGN_SECONDS
        if (
            not isinstance(self.per_model_timeout_seconds, (int, float))
            or isinstance(self.per_model_timeout_seconds, bool)
            or not (0.0 < float(self.per_model_timeout_seconds) <= max_per_model)
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "per_model_timeout_seconds exceeds approved limit or is non-positive.",
                stage="authorization",
            )
        if (
            not isinstance(self.cumulative_timeout_seconds, (int, float))
            or isinstance(self.cumulative_timeout_seconds, bool)
            or not (0.0 < float(self.cumulative_timeout_seconds) <= max_cumulative)
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "cumulative_timeout_seconds exceeds approved limit or is non-positive.",
                stage="authorization",
            )
        if self.cpu_only is not True or self.sequential_models is not True or self.max_retries != 0:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Supervision requires cpu_only=True, sequential_models=True, max_retries=0.",
                stage="authorization",
            )
        if self.stage8e_actual_mode and self.simulation_only_test_mode:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Stage 8E actual mode cannot combine with simulation_only_test_mode.",
                stage="authorization",
            )
        if self.phase9_baseline_mode and (self.simulation_only_test_mode or self.stage8e_actual_mode):
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Phase 9 baseline mode cannot combine with simulation or Stage 8E modes.",
                stage="authorization",
            )


def _controlled_subprocess_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for key in ("PATH", "SYSTEMROOT", "COMSPEC", "TEMP", "TMP", "TMPDIR", "WINDIR"):
        if key in os.environ:
            env[key] = os.environ[key]
    env["PYTHONPATH"] = str(_REPO_ROOT)
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _build_allowlisted_worker_invocation(
    spec: SupervisedWorkerSpec,
    *,
    simulation_ledger_path: Path | None,
    simulated_cumulative_ceiling: int,
    telemetry_path: Path | None,
) -> list[str]:
    exe = str(Path(sys.executable).resolve(strict=True))
    argv = [exe, "-B", "-m", "ml.nonfitting_worker", "--op", spec.operation]
    if spec.operation == WORKER_OP_IMMEDIATE_EXIT:
        argv.extend(["--exit-code", str(int(spec.exit_code))])
    elif spec.operation == WORKER_OP_BOUNDED_SLEEP:
        argv.extend(["--sleep-seconds", str(float(spec.sleep_seconds)), "--exit-code", str(int(spec.exit_code))])
    elif spec.operation == WORKER_OP_CONTROLLED_FAILURE:
        argv.extend(["--sleep-seconds", str(float(spec.sleep_seconds)), "--exit-code", str(int(spec.exit_code))])
    elif spec.operation == WORKER_OP_CONTROLLED_OUTPUT:
        argv.extend(
            [
                "--output-bytes",
                str(int(spec.output_bytes)),
                "--stream",
                spec.output_stream,
                "--sleep-seconds",
                str(float(spec.sleep_seconds)),
                "--exit-code",
                str(int(spec.exit_code)),
            ]
        )
    elif spec.operation == WORKER_OP_SIMULATED_RESERVE_AND_WAIT:
        if simulation_ledger_path is None:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "simulated_reserve_and_wait requires simulation_ledger_path.",
                stage="authorization",
            )
        argv.extend(
            [
                "--ledger-path",
                str(Path(simulation_ledger_path).resolve(strict=False)),
                "--reservation-id",
                str(spec.reservation_id),
                "--execution-id",
                str(spec.execution_id),
                "--model-type",
                spec.model_type,
                "--fold-id",
                str(int(spec.fold_id)),
                "--ceiling",
                str(int(simulated_cumulative_ceiling)),
                "--sleep-seconds",
                str(float(spec.sleep_seconds)),
                "--exit-code",
                str(int(spec.exit_code)),
            ]
        )
        if telemetry_path is not None:
            argv.extend(["--telemetry-path", str(telemetry_path)])
    else:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "Unrecognized allowlisted worker operation.",
            stage="authorization",
        )
    return argv


class _BoundedPipeDrain:
    """Daemon reader draining a binary OS pipe continuously with O(1) bounded memory."""

    def __init__(self, stream: Any, max_retained_bytes: int = MAX_RETAINED_STREAM_BYTES) -> None:
        self._stream = stream
        self._max_retained = int(max_retained_bytes)
        self._retained = bytearray()
        self.total_bytes: int = 0
        self.truncated: bool = False
        self._thread = threading.Thread(target=self._drain, daemon=True)
        self._thread.start()

    def _drain(self) -> None:
        try:
            while True:
                chunk = self._stream.read(4096)
                if not chunk:
                    break
                self.total_bytes += len(chunk)
                room = self._max_retained - len(self._retained)
                if room > 0:
                    self._retained.extend(chunk[:room])
                    if len(chunk) > room:
                        self.truncated = True
                else:
                    self.truncated = True
        except (OSError, ValueError):
            pass

    def close_and_join(self, *, force_close_stream: bool) -> dict[str, Any]:
        if force_close_stream and self._stream is not None:
            try:
                self._stream.close()
            except OSError:
                pass
        self._thread.join(timeout=0.5)
        if not force_close_stream and self._stream is not None:
            try:
                self._stream.close()
            except OSError:
                pass
        return {
            "bytes_observed": self.total_bytes,
            "retained_bytes": len(self._retained),
            "max_retained_limit": self._max_retained,
            "truncated": self.truncated,
            "raw_output_redacted": True,
        }


def _terminate_and_confirm_worker_stopped(proc: subprocess.Popen[bytes]) -> tuple[bool, bool, str]:
    """Terminate timed-out worker subprocess and confirm direct worker PID exit via proc.poll()."""
    termination_requested = True
    try:
        proc.terminate()
        try:
            proc.wait(timeout=0.5)
            return termination_requested, (proc.poll() is not None), "proc.terminate()"
        except subprocess.TimeoutExpired:
            pass
        proc.kill()
        try:
            proc.wait(timeout=0.5)
            return termination_requested, (proc.poll() is not None), "proc.kill()"
        except subprocess.TimeoutExpired:
            pass
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
                text=True,
                check=False,
            )
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass
            return termination_requested, (proc.poll() is not None), "taskkill /T /F"
    except OSError:
        pass
    return termination_requested, (proc.poll() is not None), "terminate_error"


def run_supervised_campaign(
    *,
    worker_specs: tuple[SupervisedWorkerSpec, ...] | list[SupervisedWorkerSpec],
    execution_context: ResearchTrainingExecutionContext,
    campaign_config: SupervisedCampaignConfig,
    simulation_ledger_path: Path | None = None,
    simulated_cumulative_ceiling: int = ORIGINAL_ASSIGNMENT_CEILING,
    genuine_fixture_workspace: Path | None = None,
    genuine_results_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute sequential workers with bounded pipes, monotonic deadlines, honest telemetry & scoped reconciliation.

    - Simulation mode permits ONLY allowlisted non-fitting operations.
    - Genuine mode runs ONLY when genuine authorization validates active positive allowance (>= 5*len(specs))
      and uses isolated subprocess workers (`ml.genuine_synthetic_worker`).
    """
    if campaign_config.phase9_baseline_mode:
        from ml.phase9_baselines import (
            ALLOWED_PHASE9_ACTIVE_AUTH_REFS,
            validate_phase9_baseline_authorization,
        )

        if (
            execution_context.mode != TRAINING_AUTHORIZATION_MODE_ACTUAL
            or execution_context.allow_actual_data is not True
            or execution_context.authorization_reference not in ALLOWED_PHASE9_ACTIVE_AUTH_REFS
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "phase9_baseline_mode requires actual-research context with M1-A21/M1-A21-R01 authorization.",
                stage="authorization",
                safe_context={"access_state": "REJECTED_BEFORE_ACCESS"},
            )
        if simulation_ledger_path is not None:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Phase 9 baseline campaign cannot accept a simulation_ledger_path.",
                stage="ledger_validation",
            )
        if genuine_results_dir is None:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Phase 9 baseline campaign requires genuine_results_dir.",
                stage="authorization",
            )
        if (
            not worker_specs
            or len(worker_specs) > 2
            or any(
                w.worker_kind != WORKER_KIND_PHASE9_BASELINE or w.model_type not in ALLOWED_PHASE9_BASELINE_TYPES
                for w in worker_specs
            )
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Phase 9 baseline campaign supports 1..2 approved baseline workers only.",
                stage="authorization",
            )
        ledger_target = (
            Path(execution_context.ledger_path)
            if execution_context.ledger_path is not None
            else DEFAULT_ASSIGNMENT_LEDGER_PATH
        ).resolve(strict=False)
        auth_diag = validate_phase9_baseline_authorization(
            authorization_reference=execution_context.authorization_reference,
            ledger_path=ledger_target,
            required_remaining_fits=5,
        )
        return _run_phase9_baseline_supervised_campaign(
            worker_specs=worker_specs,
            execution_context=execution_context,
            campaign_config=campaign_config,
            results_dir=Path(genuine_results_dir),
            authorized_allowance=int(auth_diag["effective_predictive_fit_allowance"]),
        )

    if campaign_config.simulation_only_test_mode:
        if any(w.worker_kind != WORKER_KIND_NONFITTING_TEST for w in worker_specs):
            validate_training_authorization(execution_context, allow_nonfitting_orchestration=False)
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Genuine predictive worker cannot run in simulation_only_test_mode.",
                stage="authorization",
                safe_context={"access_state": "REJECTED_BEFORE_ACCESS"},
            )
    else:
        auth_diag = validate_training_authorization(execution_context, allow_nonfitting_orchestration=False)
        if (
            int(auth_diag.get("effective_predictive_fit_allowance", 0)) < 1
            or any(w.worker_kind != WORKER_KIND_GENUINE_PREDICTIVE for w in worker_specs)
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Genuine predictive worker execution is not authorized or mixed with non-genuine workers.",
                stage="authorization",
                safe_context={"access_state": "REJECTED_BEFORE_ACCESS"},
            )
        if campaign_config.stage8e_actual_mode:
            if (
                execution_context.mode != TRAINING_AUTHORIZATION_MODE_ACTUAL
                or execution_context.allow_actual_data is not True
                or execution_context.authorization_reference != APPROVED_M1_A20_ACTUAL_AUTH_REFERENCE
            ):
                raise TrainingPipelineError(
                    TrainingErrorCode.AUTHORIZATION_DENIED,
                    "stage8e_actual_mode requires actual-research context with M1-A20 authorization.",
                    stage="authorization",
                    safe_context={"access_state": "REJECTED_BEFORE_ACCESS"},
                )
        elif execution_context.mode == TRAINING_AUTHORIZATION_MODE_ACTUAL or execution_context.allow_actual_data is True:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Actual V2 training supervision requires explicit stage8e_actual_mode=True.",
                stage="authorization",
                safe_context={"access_state": "REJECTED_BEFORE_ACCESS"},
            )
        if simulation_ledger_path is not None:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Genuine supervised campaign cannot accept a simulation_ledger_path.",
                stage="ledger_validation",
            )
        if genuine_results_dir is None or (not campaign_config.stage8e_actual_mode and genuine_fixture_workspace is None):
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Genuine supervised campaign requires genuine_results_dir (and genuine_fixture_workspace for synthetic mode).",
                stage="authorization",
            )
        if not worker_specs or len(worker_specs) > 3:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Genuine campaign supports 1..3 approved sequential model workers.",
                stage="authorization",
            )
        return _run_genuine_supervised_campaign(
            worker_specs=worker_specs,
            execution_context=execution_context,
            campaign_config=campaign_config,
            fixture_workspace=Path(genuine_fixture_workspace) if genuine_fixture_workspace is not None else (_REPO_ROOT / "runtime" / "unused_stage8e_ws"),
            results_dir=Path(genuine_results_dir),
            authorized_allowance=int(auth_diag["effective_predictive_fit_allowance"]),
        )

    sim_ledger_resolved: Path | None = None
    if simulation_ledger_path is not None:
        sim_ledger_resolved = Path(simulation_ledger_path).resolve(strict=False)
        if sim_ledger_resolved == DEFAULT_ASSIGNMENT_LEDGER_PATH.resolve(strict=False):
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Supervised simulation campaign cannot use genuine assignment ledger path.",
                stage="ledger_validation",
            )

    worker_source_evidence = inspect_allowlisted_worker_source_safety()
    if worker_source_evidence["contains_predictive_estimator_code"]:
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Allowlisted worker module failed static zero-predictive-code inspection.",
            stage="authorization",
        )

    campaign_t0 = time.monotonic()
    campaign_deadline = campaign_t0 + float(campaign_config.cumulative_timeout_seconds)
    outcomes: list[dict[str, Any]] = []
    workers_launched = 0
    retries_executed = 0
    campaign_aborted = False
    abort_reason: str | None = None
    termination_unconfirmed = False
    unexpected_fit_violation = False

    allowlisted_no_learning_workers = 0
    child_tripwire_verified_workers = 0
    unavailable_child_telemetry_workers = 0

    creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    controlled_env = _controlled_subprocess_env()

    with predictive_fit_tripwire() as parent_tripwire:
        for spec in worker_specs:
            if not isinstance(spec, SupervisedWorkerSpec):
                raise TrainingPipelineError(
                    TrainingErrorCode.INVALID_TRAINING_REQUEST,
                    "All workers must be validated SupervisedWorkerSpec instances.",
                    stage="authorization",
                )

            now = time.monotonic()
            remaining_campaign = campaign_deadline - now
            if remaining_campaign <= 0.0:
                campaign_aborted = True
                abort_reason = "CUMULATIVE_DEADLINE_EXHAUSTED_BEFORE_LAUNCH"
                outcomes.append(
                    {
                        "worker_id": spec.worker_id,
                        "model_type": spec.model_type,
                        "worker_kind": spec.worker_kind,
                        "operation": spec.operation,
                        "worker_launched": False,
                        "timeout_triggered": True,
                        "timeout_reason": "CUMULATIVE_TIMEOUT_PRE_LAUNCH",
                        "termination_requested": False,
                        "termination_confirmed": False,
                        "exit_code": None,
                        "observed_elapsed_seconds": 0.0,
                        "fit_telemetry": {
                            "scope_classification": "NOT_LAUNCHED",
                            "observed_child_underlying_fits": None,
                        },
                    }
                )
                break

            telemetry_path: Path | None = None
            if spec.operation == WORKER_OP_SIMULATED_RESERVE_AND_WAIT and sim_ledger_resolved is not None:
                telemetry_path = sim_ledger_resolved.parent / f".worker_telem_{spec.worker_id}_{time.perf_counter_ns()}.json"
                if telemetry_path.exists():
                    telemetry_path.unlink()

            argv = _build_allowlisted_worker_invocation(
                spec,
                simulation_ledger_path=sim_ledger_resolved,
                simulated_cumulative_ceiling=simulated_cumulative_ceiling,
                telemetry_path=telemetry_path,
            )

            ledger_before = (
                load_simulation_ledger(
                    sim_ledger_resolved,
                    simulated_cumulative_ceiling=simulated_cumulative_ceiling,
                ).to_sanitized_dict()
                if sim_ledger_resolved is not None
                else None
            )

            worker_start = time.monotonic()
            per_model_deadline = worker_start + float(campaign_config.per_model_timeout_seconds)
            effective_deadline = min(per_model_deadline, campaign_deadline)
            expected_timeout_kind = (
                "CUMULATIVE_TIMEOUT" if campaign_deadline < per_model_deadline else "PER_MODEL_TIMEOUT"
            )

            proc = subprocess.Popen(
                argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                shell=False,
                cwd=str(_REPO_ROOT),
                env=controlled_env,
                creationflags=creation_flags,
            )
            workers_launched += 1
            stdout_drain = _BoundedPipeDrain(proc.stdout)
            stderr_drain = _BoundedPipeDrain(proc.stderr)

            timed_out = False
            while True:
                rc = proc.poll()
                if rc is not None:
                    break
                if time.monotonic() >= effective_deadline:
                    timed_out = True
                    break
                time.sleep(float(campaign_config.poll_interval_seconds))

            termination_requested = False
            termination_confirmed = False
            termination_method = "none"
            if timed_out:
                termination_requested, termination_confirmed, termination_method = (
                    _terminate_and_confirm_worker_stopped(proc)
                )
            else:
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    pass
                termination_confirmed = proc.poll() is not None

            stdout_summary = stdout_drain.close_and_join(force_close_stream=timed_out)
            stderr_summary = stderr_drain.close_and_join(force_close_stream=timed_out)
            elapsed = round(time.monotonic() - worker_start, 4)
            exit_code = proc.poll()

            # Read honest child-process telemetry (never synthesize 0 from missing telemetry)
            child_telemetry_record: dict[str, Any]
            if spec.operation == WORKER_OP_SIMULATED_RESERVE_AND_WAIT:
                if telemetry_path is not None and telemetry_path.exists():
                    try:
                        parsed = json.loads(telemetry_path.read_text(encoding="utf-8"))
                        observed_child_fits = parsed.get("actual_underlying_predictive_fits")
                        blocked_child_calls = int(parsed.get("blocked_invocations", 0))
                        if isinstance(observed_child_fits, int) and observed_child_fits > 0 or blocked_child_calls > 0:
                            unexpected_fit_violation = True
                        child_telemetry_record = {
                            "scope_classification": "INSTRUMENTED_CHILD_TRIPWIRE_VERIFIED",
                            "child_tripwire_active": bool(parsed.get("child_tripwire_active", False)),
                            "blocked_invocations": blocked_child_calls,
                            "observed_child_underlying_fits": observed_child_fits,
                            "parent_tripwire_covers_subprocess": False,
                            "worker_source_evidence": worker_source_evidence,
                        }
                        child_tripwire_verified_workers += 1
                    except Exception:
                        child_telemetry_record = {
                            "scope_classification": "UNKNOWN_CORRUPTED_CHILD_TELEMETRY",
                            "child_tripwire_active": True,
                            "blocked_invocations": None,
                            "observed_child_underlying_fits": None,
                            "parent_tripwire_covers_subprocess": False,
                            "worker_source_evidence": worker_source_evidence,
                        }
                        unavailable_child_telemetry_workers += 1
                    finally:
                        try:
                            telemetry_path.unlink(missing_ok=True)
                        except OSError:
                            pass
                else:
                    child_telemetry_record = {
                        "scope_classification": "UNAVAILABLE_WORKER_TERMINATED_BEFORE_TELEMETRY_FLUSH",
                        "child_tripwire_active": True,
                        "blocked_invocations": None,
                        "observed_child_underlying_fits": None,
                        "parent_tripwire_covers_subprocess": False,
                        "worker_source_evidence": worker_source_evidence,
                    }
                    unavailable_child_telemetry_workers += 1
            else:
                allowlisted_no_learning_workers += 1
                child_telemetry_record = {
                    "scope_classification": "ALLOWLISTED_WORKER_NO_LEARNING_CODE",
                    "child_tripwire_active": False,
                    "observed_child_underlying_fits": None,
                    "parent_tripwire_covers_subprocess": False,
                    "worker_source_evidence": worker_source_evidence,
                }

            if timed_out and not termination_confirmed:
                termination_unconfirmed = True
                campaign_aborted = True
                abort_reason = "UNRESOLVED_WORKER_TERMINATION"
                outcomes.append(
                    {
                        "worker_id": spec.worker_id,
                        "model_type": spec.model_type,
                        "worker_kind": spec.worker_kind,
                        "operation": spec.operation,
                        "worker_launched": True,
                        "observed_elapsed_seconds": elapsed,
                        "timeout_triggered": True,
                        "timeout_reason": expected_timeout_kind,
                        "termination_requested": termination_requested,
                        "termination_confirmed": False,
                        "termination_method": termination_method,
                        "reconciliation_performed": False,
                        "exit_code": exit_code,
                        "output_summary": {"stdout": stdout_summary, "stderr": stderr_summary},
                        "fit_telemetry": child_telemetry_record,
                        "ledger_before": ledger_before,
                        "ledger_after": ledger_before,
                    }
                )
                break

            # Reservation-specific interruption reconciliation ONLY after confirmed worker stop
            reconciliation_performed = False
            ledger_after = ledger_before
            if sim_ledger_resolved is not None:
                if (timed_out or (exit_code is not None and exit_code != 0)) and (
                    spec.execution_id is not None or spec.reservation_id is not None
                ):
                    if not termination_confirmed:
                        termination_unconfirmed = True
                        campaign_aborted = True
                        abort_reason = "UNRESOLVED_WORKER_TERMINATION"
                        break
                    current_snap = load_simulation_ledger(
                        sim_ledger_resolved,
                        simulated_cumulative_ceiling=simulated_cumulative_ceiling,
                    )
                    owned_res_ids = (
                        (spec.reservation_id,)
                        if spec.reservation_id is not None and spec.reservation_id in current_snap.reservations
                        else None
                    )
                    if owned_res_ids is not None or any(
                        r.get("execution_id") == spec.execution_id and r.get("status") == "PENDING"
                        for r in current_snap.reservations.values()
                    ):
                        ledger_after = reconcile_simulated_interrupted_reservations(
                            sim_ledger_resolved,
                            execution_id=spec.execution_id,
                            reservation_ids=owned_res_ids,
                            require_explicit_ownership=True,
                            simulated_cumulative_ceiling=simulated_cumulative_ceiling,
                        ).to_sanitized_dict()
                        reconciliation_performed = True
                    else:
                        ledger_after = current_snap.to_sanitized_dict()
                else:
                    ledger_after = load_simulation_ledger(
                        sim_ledger_resolved,
                        simulated_cumulative_ceiling=simulated_cumulative_ceiling,
                    ).to_sanitized_dict()

            outcomes.append(
                {
                    "worker_id": spec.worker_id,
                    "model_type": spec.model_type,
                    "worker_kind": spec.worker_kind,
                    "operation": spec.operation,
                    "execution_id": spec.execution_id,
                    "reservation_id": spec.reservation_id,
                    "worker_launched": True,
                    "observed_elapsed_seconds": elapsed,
                    "per_model_limit_seconds": float(campaign_config.per_model_timeout_seconds),
                    "cumulative_limit_seconds": float(campaign_config.cumulative_timeout_seconds),
                    "timeout_triggered": timed_out,
                    "timeout_reason": expected_timeout_kind if timed_out else None,
                    "termination_requested": termination_requested,
                    "termination_confirmed": termination_confirmed,
                    "termination_method": termination_method,
                    "reconciliation_performed": reconciliation_performed,
                    "exit_code": exit_code,
                    "output_summary": {"stdout": stdout_summary, "stderr": stderr_summary},
                    "fit_telemetry": child_telemetry_record,
                    "ledger_before": ledger_before,
                    "ledger_after": ledger_after,
                }
            )

            if unexpected_fit_violation:
                campaign_aborted = True
                abort_reason = "UNEXPECTED_PREDICTIVE_FIT_DETECTED"
                raise TrainingPipelineError(
                    TrainingErrorCode.AUTHORIZATION_DENIED,
                    "Unexpected predictive fit activity detected in supervised worker.",
                    stage="predictive_fit_tripwire",
                )

            if timed_out or exit_code != 0:
                campaign_aborted = True
                abort_reason = expected_timeout_kind if timed_out else "WORKER_NONZERO_EXIT"
                break

    if parent_tripwire.actual_underlying_predictive_fits > 0 or parent_tripwire.blocked_invocations > 0:
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Unexpected predictive fit activity detected in supervisor parent process.",
            stage="predictive_fit_tripwire",
        )

    status = (
        "UNRESOLVED_TERMINATION"
        if termination_unconfirmed
        else ("ABORTED_TIMEOUT_OR_ERROR" if campaign_aborted else "COMPLETED_NONFITTING_SUPERVISION")
    )
    return {
        "status": status,
        "simulation_only_test_mode": True,
        "workers_launched": workers_launched,
        "retries_executed": retries_executed,
        "campaign_aborted": campaign_aborted,
        "abort_reason": abort_reason,
        "termination_unconfirmed": termination_unconfirmed,
        "total_campaign_elapsed_seconds": round(time.monotonic() - campaign_t0, 4),
        "termination_scope_note": (
            "proc.poll() is not None confirms direct worker PID exit; taskkill /T /F is best-effort on Windows "
            "process groups without kernel cgroup containment guarantees."
        ),
        "predictive_fit_telemetry": {
            "parent_process": {
                "instrumented": True,
                "blocked_invocations": int(parent_tripwire.blocked_invocations),
                "measured_underlying_fits": int(parent_tripwire.actual_underlying_predictive_fits),
                "covers_child_subprocesses": False,
            },
            "allowlisted_no_learning_workers": allowlisted_no_learning_workers,
            "child_tripwire_verified_workers": child_tripwire_verified_workers,
            "unavailable_or_terminated_child_telemetry_workers": unavailable_child_telemetry_workers,
            "unexpected_fit_violation_detected": unexpected_fit_violation,
        },
        "worker_outcomes": outcomes,
    }


def _run_genuine_supervised_campaign(
    *,
    worker_specs: tuple[SupervisedWorkerSpec, ...] | list[SupervisedWorkerSpec],
    execution_context: ResearchTrainingExecutionContext,
    campaign_config: SupervisedCampaignConfig,
    fixture_workspace: Path,
    results_dir: Path,
    authorized_allowance: int,
) -> dict[str, Any]:
    """Execute sequential authorization-gated genuine workers (`ml.genuine_synthetic_worker`) under supervision."""
    ledger_target = (
        Path(execution_context.ledger_path)
        if execution_context.ledger_path is not None
        else DEFAULT_ASSIGNMENT_LEDGER_PATH
    ).resolve(strict=False)
    pre_snap = load_assignment_ledger(
        ledger_target,
        expected_authorization_reference=execution_context.authorization_reference,
    )
    if (
        pre_snap.ledger_scope != GENUINE_LEDGER_SCOPE
        or pre_snap.authorization_state != "ACTIVE"
        or pre_snap.active_pending_attempts != 0
        or pre_snap.effective_allowance() < 5
    ):
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Genuine ledger preconditions failed for supervised campaign launch.",
            stage="ledger_validation",
        )

    if not campaign_config.stage8e_actual_mode:
        fixture_workspace.mkdir(parents=True, exist_ok=True)
    results_dir.mkdir(parents=True, exist_ok=True)

    exe = str(Path(sys.executable).resolve(strict=True))
    controlled_env = _controlled_subprocess_env()
    creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0

    campaign_t0 = time.monotonic()
    campaign_deadline = campaign_t0 + float(campaign_config.cumulative_timeout_seconds)
    workers_launched = 0
    retries_executed = 0
    campaign_aborted = False
    abort_reason: str | None = None
    termination_unconfirmed = False
    outcomes: list[dict[str, Any]] = []

    default_trials = {
        "logistic_regression": "trial_logreg_balanced",
        "random_forest": "trial_rf_balanced_sub",
        "xgboost": "trial_xgb_fixed_spw2",
    }

    with predictive_fit_tripwire() as parent_tripwire:
        for spec in worker_specs:
            now = time.monotonic()
            if campaign_deadline - now <= 0.0:
                campaign_aborted = True
                abort_reason = "CUMULATIVE_DEADLINE_EXHAUSTED_BEFORE_LAUNCH"
                outcomes.append(
                    {
                        "worker_id": spec.worker_id,
                        "model_type": spec.model_type,
                        "worker_kind": spec.worker_kind,
                        "worker_launched": False,
                        "timeout_triggered": True,
                        "timeout_reason": "CUMULATIVE_TIMEOUT_PRE_LAUNCH",
                        "termination_confirmed": False,
                        "exit_code": None,
                        "observed_elapsed_seconds": 0.0,
                    }
                )
                break

            trial_id = spec.trial_id if spec.trial_id is not None else default_trials[spec.model_type]
            expected_exec_id = f"{spec.campaign_id}__{trial_id}__principal"
            model_ws = fixture_workspace / spec.model_type
            result_json = results_dir / f"{spec.model_type}_result.json"
            if result_json.exists():
                result_json.unlink()

            if campaign_config.stage8e_actual_mode:
                argv = [
                    exe,
                    "-B",
                    "-m",
                    "ml.genuine_stage8e_worker",
                    "--model-type",
                    spec.model_type,
                    "--campaign-id",
                    spec.campaign_id,
                    "--trial-id",
                    trial_id,
                    "--authorization-reference",
                    str(execution_context.authorization_reference),
                    "--ledger-path",
                    str(ledger_target),
                    "--max-run-seconds",
                    str(float(campaign_config.per_model_timeout_seconds)),
                    "--result-json-path",
                    str(result_json),
                ]
            else:
                argv = [
                    exe,
                    "-B",
                    "-m",
                    "ml.genuine_synthetic_worker",
                    "--model-type",
                    spec.model_type,
                    "--campaign-id",
                    spec.campaign_id,
                    "--trial-id",
                    trial_id,
                    "--authorization-reference",
                    str(execution_context.authorization_reference),
                    "--ledger-path",
                    str(ledger_target),
                    "--fixture-workspace",
                    str(model_ws),
                    "--result-json-path",
                    str(result_json),
                ]

            ledger_before = load_assignment_ledger(
                ledger_target, expected_authorization_reference=execution_context.authorization_reference
            ).to_sanitized_dict()

            worker_start = time.monotonic()
            per_model_deadline = worker_start + float(campaign_config.per_model_timeout_seconds)
            effective_deadline = min(per_model_deadline, campaign_deadline)
            expected_timeout_kind = (
                "CUMULATIVE_TIMEOUT" if campaign_deadline < per_model_deadline else "PER_MODEL_TIMEOUT"
            )

            proc = subprocess.Popen(
                argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                shell=False,
                cwd=str(_REPO_ROOT),
                env=controlled_env,
                creationflags=creation_flags,
            )
            workers_launched += 1
            stdout_drain = _BoundedPipeDrain(proc.stdout)
            stderr_drain = _BoundedPipeDrain(proc.stderr)

            timed_out = False
            while True:
                if proc.poll() is not None:
                    break
                if time.monotonic() >= effective_deadline:
                    timed_out = True
                    break
                time.sleep(float(campaign_config.poll_interval_seconds))

            termination_requested = False
            termination_confirmed = False
            termination_method = "none"
            if timed_out:
                termination_requested, termination_confirmed, termination_method = (
                    _terminate_and_confirm_worker_stopped(proc)
                )
            else:
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    pass
                termination_confirmed = proc.poll() is not None

            stdout_summary = stdout_drain.close_and_join(force_close_stream=timed_out)
            stderr_summary = stderr_drain.close_and_join(force_close_stream=timed_out)
            elapsed = round(time.monotonic() - worker_start, 4)
            exit_code = proc.poll()

            if timed_out and not termination_confirmed:
                termination_unconfirmed = True
                campaign_aborted = True
                abort_reason = "UNRESOLVED_WORKER_TERMINATION"
                outcomes.append(
                    {
                        "worker_id": spec.worker_id,
                        "model_type": spec.model_type,
                        "execution_id": expected_exec_id,
                        "worker_launched": True,
                        "observed_elapsed_seconds": elapsed,
                        "timeout_triggered": True,
                        "timeout_reason": expected_timeout_kind,
                        "termination_requested": termination_requested,
                        "termination_confirmed": False,
                        "termination_method": termination_method,
                        "reconciliation_performed": False,
                        "exit_code": exit_code,
                        "output_summary": {"stdout": stdout_summary, "stderr": stderr_summary},
                    }
                )
                break

            reconciliation_performed = False
            if timed_out or exit_code != 0:
                current_snap = load_assignment_ledger(
                    ledger_target, expected_authorization_reference=execution_context.authorization_reference
                )
                if any(
                    r.get("execution_id") == expected_exec_id and r.get("status") == "PENDING"
                    for r in current_snap.reservations.values()
                ):
                    reconcile_interrupted_reservations(ledger_target, execution_id=expected_exec_id)
                    reconciliation_performed = True

            worker_payload: dict[str, Any] | None = None
            if not timed_out and exit_code == 0:
                if not result_json.exists():
                    campaign_aborted = True
                    abort_reason = "MISSING_WORKER_RESULT_JSON"
                else:
                    worker_payload = json.loads(result_json.read_text(encoding="utf-8"))
                    obs = (worker_payload or {}).get("fit_observer_telemetry") or {}
                    obs_fits = obs.get("underlying_predictive_estimator_fits")
                    if obs_fits != 5:
                        campaign_aborted = True
                        abort_reason = "UNEXPECTED_PREDICTIVE_FIT_COUNT"
            else:
                if result_json.exists():
                    try:
                        worker_payload = json.loads(result_json.read_text(encoding="utf-8"))
                    except Exception:
                        worker_payload = None

            ledger_after = load_assignment_ledger(
                ledger_target, expected_authorization_reference=execution_context.authorization_reference
            ).to_sanitized_dict()

            outcomes.append(
                {
                    "worker_id": spec.worker_id,
                    "model_type": spec.model_type,
                    "worker_kind": spec.worker_kind,
                    "execution_id": expected_exec_id,
                    "worker_launched": True,
                    "observed_elapsed_seconds": elapsed,
                    "per_model_limit_seconds": float(campaign_config.per_model_timeout_seconds),
                    "cumulative_limit_seconds": float(campaign_config.cumulative_timeout_seconds),
                    "timeout_triggered": timed_out,
                    "timeout_reason": expected_timeout_kind if timed_out else None,
                    "termination_requested": termination_requested,
                    "termination_confirmed": termination_confirmed,
                    "termination_method": termination_method,
                    "reconciliation_performed": reconciliation_performed,
                    "exit_code": exit_code,
                    "output_summary": {"stdout": stdout_summary, "stderr": stderr_summary},
                    "ledger_before": ledger_before,
                    "ledger_after": ledger_after,
                    "worker_result_path": str(result_json) if result_json.exists() else None,
                    "worker_payload": worker_payload,
                }
            )

            if campaign_aborted or timed_out or exit_code != 0:
                campaign_aborted = True
                if abort_reason is None:
                    abort_reason = expected_timeout_kind if timed_out else "WORKER_NONZERO_EXIT"
                break

    if parent_tripwire.actual_underlying_predictive_fits > 0 or parent_tripwire.blocked_invocations > 0:
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Supervisor parent process unexpectedly executed or attempted predictive fitting.",
            stage="predictive_fit_tripwire",
        )

    final_snap = load_assignment_ledger(
        ledger_target, expected_authorization_reference=execution_context.authorization_reference
    )
    ok_status = (
        "COMPLETED_GENUINE_STAGE8E_SUPERVISION"
        if campaign_config.stage8e_actual_mode
        else "COMPLETED_GENUINE_SYNTHETIC_SUPERVISION"
    )
    status = (
        "UNRESOLVED_TERMINATION"
        if termination_unconfirmed
        else ("ABORTED_TIMEOUT_OR_ERROR" if campaign_aborted else ok_status)
    )
    return {
        "status": status,
        "simulation_only_test_mode": False,
        "authorized_allowance": int(authorized_allowance),
        "workers_launched": workers_launched,
        "retries_executed": retries_executed,
        "campaign_aborted": campaign_aborted,
        "abort_reason": abort_reason,
        "termination_unconfirmed": termination_unconfirmed,
        "total_campaign_elapsed_seconds": round(time.monotonic() - campaign_t0, 4),
        "termination_scope_note": (
            "proc.poll() is not None confirms direct worker PID exit; taskkill /T /F is best-effort on Windows "
            "process groups without kernel cgroup containment guarantees."
        ),
        "parent_supervisor_tripwire": {
            "instrumented": True,
            "blocked_invocations": int(parent_tripwire.blocked_invocations),
            "measured_underlying_fits": int(parent_tripwire.actual_underlying_predictive_fits),
            "covers_child_subprocesses": False,
        },
        "final_ledger_snapshot": final_snap.to_sanitized_dict(),
        "worker_outcomes": outcomes,
    }


def _run_phase9_baseline_supervised_campaign(
    *,
    worker_specs: tuple[SupervisedWorkerSpec, ...] | list[SupervisedWorkerSpec],
    execution_context: ResearchTrainingExecutionContext,
    campaign_config: SupervisedCampaignConfig,
    results_dir: Path,
    authorized_allowance: int,
) -> dict[str, Any]:
    """Execute sequential authorization-gated Phase 9 baseline workers under strict supervision."""
    from ml.phase9_baselines import FIXED_PHASE9_BASELINE_SPECS, resolve_phase9_execution_id

    auth_ref = str(execution_context.authorization_reference)
    ledger_target = (
        Path(execution_context.ledger_path)
        if execution_context.ledger_path is not None
        else DEFAULT_ASSIGNMENT_LEDGER_PATH
    ).resolve(strict=False)
    pre_snap = load_assignment_ledger(
        ledger_target,
        expected_authorization_reference=auth_ref,
    )
    if (
        pre_snap.ledger_scope != GENUINE_LEDGER_SCOPE
        or pre_snap.authorization_state != "ACTIVE"
        or pre_snap.active_pending_attempts != 0
        or pre_snap.effective_allowance() < 5
    ):
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Genuine ledger preconditions failed for Phase 9 baseline campaign launch.",
            stage="ledger_validation",
        )

    results_dir.mkdir(parents=True, exist_ok=True)
    exe = str(Path(sys.executable).resolve(strict=True))
    controlled_env = _controlled_subprocess_env()
    creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0

    campaign_t0 = time.monotonic()
    campaign_deadline = campaign_t0 + float(campaign_config.cumulative_timeout_seconds)
    workers_launched = 0
    retries_executed = 0
    campaign_aborted = False
    abort_reason: str | None = None
    termination_unconfirmed = False
    outcomes: list[dict[str, Any]] = []

    with predictive_fit_tripwire() as parent_tripwire:
        for spec in worker_specs:
            now = time.monotonic()
            if campaign_deadline - now <= 0.0:
                campaign_aborted = True
                abort_reason = "CUMULATIVE_DEADLINE_EXHAUSTED_BEFORE_LAUNCH"
                outcomes.append(
                    {
                        "worker_id": spec.worker_id,
                        "model_type": spec.model_type,
                        "worker_kind": spec.worker_kind,
                        "worker_launched": False,
                        "timeout_triggered": True,
                        "timeout_reason": "CUMULATIVE_TIMEOUT_PRE_LAUNCH",
                        "termination_confirmed": False,
                        "exit_code": None,
                        "observed_elapsed_seconds": 0.0,
                    }
                )
                break

            base_spec = FIXED_PHASE9_BASELINE_SPECS[spec.model_type]
            trial_id = str(base_spec["trial_id"])
            expected_exec_id = resolve_phase9_execution_id(spec.model_type, auth_ref)
            if spec.trial_id != trial_id:
                raise TrainingPipelineError(
                    TrainingErrorCode.INVALID_TRAINING_REQUEST,
                    "Phase 9 baseline worker trial_id disagreed with fixed specification.",
                    stage="authorization",
                )
            result_json = results_dir / f"{spec.model_type}_result.json"
            if result_json.exists():
                result_json.unlink()

            argv = [
                exe,
                "-B",
                "-m",
                "ml.genuine_phase9_baseline_worker",
                "--baseline-type",
                spec.model_type,
                "--trial-id",
                trial_id,
                "--authorization-reference",
                auth_ref,
                "--ledger-path",
                str(ledger_target),
                "--max-run-seconds",
                str(float(campaign_config.per_model_timeout_seconds)),
                "--result-json-path",
                str(result_json),
            ]

            ledger_before = load_assignment_ledger(
                ledger_target, expected_authorization_reference=auth_ref
            ).to_sanitized_dict()

            worker_start = time.monotonic()
            per_model_deadline = worker_start + float(campaign_config.per_model_timeout_seconds)
            effective_deadline = min(per_model_deadline, campaign_deadline)
            expected_timeout_kind = (
                "CUMULATIVE_TIMEOUT" if campaign_deadline < per_model_deadline else "PER_MODEL_TIMEOUT"
            )

            proc = subprocess.Popen(
                argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                shell=False,
                cwd=str(_REPO_ROOT),
                env=controlled_env,
                creationflags=creation_flags,
            )
            workers_launched += 1
            stdout_drain = _BoundedPipeDrain(proc.stdout)
            stderr_drain = _BoundedPipeDrain(proc.stderr)

            timed_out = False
            while True:
                if proc.poll() is not None:
                    break
                if time.monotonic() >= effective_deadline:
                    timed_out = True
                    break
                time.sleep(float(campaign_config.poll_interval_seconds))

            termination_requested = False
            termination_confirmed = False
            termination_method = "none"
            if timed_out:
                termination_requested, termination_confirmed, termination_method = (
                    _terminate_and_confirm_worker_stopped(proc)
                )
            else:
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    pass
                termination_confirmed = proc.poll() is not None

            stdout_summary = stdout_drain.close_and_join(force_close_stream=timed_out)
            stderr_summary = stderr_drain.close_and_join(force_close_stream=timed_out)
            elapsed = round(time.monotonic() - worker_start, 4)
            exit_code = proc.poll()

            if timed_out and not termination_confirmed:
                termination_unconfirmed = True
                campaign_aborted = True
                abort_reason = "UNRESOLVED_WORKER_TERMINATION"
                outcomes.append(
                    {
                        "worker_id": spec.worker_id,
                        "model_type": spec.model_type,
                        "execution_id": expected_exec_id,
                        "worker_launched": True,
                        "observed_elapsed_seconds": elapsed,
                        "timeout_triggered": True,
                        "timeout_reason": expected_timeout_kind,
                        "termination_requested": termination_requested,
                        "termination_confirmed": False,
                        "termination_method": termination_method,
                        "reconciliation_performed": False,
                        "exit_code": exit_code,
                        "output_summary": {"stdout": stdout_summary, "stderr": stderr_summary},
                    }
                )
                break

            reconciliation_performed = False
            if timed_out or exit_code != 0:
                current_snap = load_assignment_ledger(
                    ledger_target, expected_authorization_reference=auth_ref
                )
                if any(
                    r.get("execution_id") == expected_exec_id and r.get("status") == "PENDING"
                    for r in current_snap.reservations.values()
                ):
                    reconcile_interrupted_reservations(ledger_target, execution_id=expected_exec_id)
                    reconciliation_performed = True

            worker_payload: dict[str, Any] | None = None
            if not timed_out and exit_code == 0:
                if not result_json.exists():
                    campaign_aborted = True
                    abort_reason = "MISSING_WORKER_RESULT_JSON"
                else:
                    worker_payload = json.loads(result_json.read_text(encoding="utf-8"))
                    obs = (worker_payload or {}).get("fit_observer_telemetry") or {}
                    obs_fits = obs.get("underlying_predictive_estimator_fits")
                    if obs_fits != 5:
                        campaign_aborted = True
                        abort_reason = "UNEXPECTED_PREDICTIVE_FIT_COUNT"
            else:
                if result_json.exists():
                    try:
                        worker_payload = json.loads(result_json.read_text(encoding="utf-8"))
                    except Exception:
                        worker_payload = None

            ledger_after = load_assignment_ledger(
                ledger_target, expected_authorization_reference=auth_ref
            ).to_sanitized_dict()

            outcomes.append(
                {
                    "worker_id": spec.worker_id,
                    "model_type": spec.model_type,
                    "worker_kind": spec.worker_kind,
                    "execution_id": expected_exec_id,
                    "worker_launched": True,
                    "observed_elapsed_seconds": elapsed,
                    "per_model_limit_seconds": float(campaign_config.per_model_timeout_seconds),
                    "cumulative_limit_seconds": float(campaign_config.cumulative_timeout_seconds),
                    "timeout_triggered": timed_out,
                    "timeout_reason": expected_timeout_kind if timed_out else None,
                    "termination_requested": termination_requested,
                    "termination_confirmed": termination_confirmed,
                    "termination_method": termination_method,
                    "reconciliation_performed": reconciliation_performed,
                    "exit_code": exit_code,
                    "output_summary": {"stdout": stdout_summary, "stderr": stderr_summary},
                    "ledger_before": ledger_before,
                    "ledger_after": ledger_after,
                    "worker_result_path": str(result_json) if result_json.exists() else None,
                    "worker_payload": worker_payload,
                }
            )

            if campaign_aborted or timed_out or exit_code != 0:
                campaign_aborted = True
                if abort_reason is None:
                    abort_reason = expected_timeout_kind if timed_out else "WORKER_NONZERO_EXIT"
                break

    if parent_tripwire.actual_underlying_predictive_fits > 0 or parent_tripwire.blocked_invocations > 0:
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Supervisor parent process unexpectedly executed or attempted predictive fitting.",
            stage="predictive_fit_tripwire",
        )

    final_snap = load_assignment_ledger(
        ledger_target, expected_authorization_reference=auth_ref
    )
    status = (
        "UNRESOLVED_TERMINATION"
        if termination_unconfirmed
        else ("ABORTED_TIMEOUT_OR_ERROR" if campaign_aborted else "COMPLETED_GENUINE_PHASE9_BASELINE_SUPERVISION")
    )
    return {
        "status": status,
        "simulation_only_test_mode": False,
        "phase9_baseline_mode": True,
        "authorized_allowance": int(authorized_allowance),
        "workers_launched": workers_launched,
        "retries_executed": retries_executed,
        "campaign_aborted": campaign_aborted,
        "abort_reason": abort_reason,
        "termination_unconfirmed": termination_unconfirmed,
        "total_campaign_elapsed_seconds": round(time.monotonic() - campaign_t0, 4),
        "termination_scope_note": (
            "proc.poll() is not None confirms direct worker PID exit; taskkill /T /F is best-effort on Windows "
            "process groups without kernel cgroup containment guarantees."
        ),
        "parent_supervisor_tripwire": {
            "instrumented": True,
            "blocked_invocations": int(parent_tripwire.blocked_invocations),
            "measured_underlying_fits": int(parent_tripwire.actual_underlying_predictive_fits),
            "covers_child_subprocesses": False,
        },
        "final_ledger_snapshot": final_snap.to_sanitized_dict(),
        "worker_outcomes": outcomes,
    }
