"""Single trusted public entry point for Phase 8 local research training (`LOCAL_SUPERVISED_RESEARCH_ONLY`).

Under M1-A16 (`M1-A16-FINAL-CONTROL-CLOSURE-NO-PREDICTIVE-FIT-01`):
- `run_research_training` enforces synchronized persistent ledger checks, strict outer error sanitization,
  and blocks all predictive fitting (allowance=0).
- `run_nonfitting_orchestration_verification` is a separate isolated test-only non-fitting orchestrator
  returning explicitly marked simulation-only results (`eligible_for_trained_candidate=False`).
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any

from ml.research_dataset import ResearchDatasetContext, load_synthetic_research_test_dataset
from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    load_assignment_ledger,
    predictive_fit_observer,
    predictive_fit_tripwire,
)
from ml.training_execution import execute_grouped_training_folds
from ml.training_results import ResearchTrainingResult
from ml.training_validation import (
    ACTUAL_DEV_EXECUTION_SCOPE,
    APPROVED_M1_A18_SYNTHETIC_AUTH_REFERENCE,
    APPROVED_M1_A20_ACTUAL_AUTH_REFERENCE,
    APPROVED_M1_A22_PHASE10_AUTH_REFERENCE,
    SYNTHETIC_EXECUTION_SCOPE,
    TRAINING_AUTHORIZATION_MODE_ACTUAL,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
    FitBudgetTracker,
    ResearchTrainingExecutionContext,
    ResearchTrainingRequest,
    TrainingErrorCode,
    TrainingPipelineError,
    validate_actual_development_dataset_and_splits,
    validate_synthetic_dataset_and_splits,
    validate_training_authorization,
    validate_training_request,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent


def build_synthetic_research_fixture_context(
    disposable_workspace: Path,
    *,
    num_patients: int = 80,
) -> tuple[ResearchDatasetContext, dict[str, Any]]:
    """Create a disposable V2-schema synthetic fixture & validated ResearchDatasetContext (zero actual data)."""
    from scripts.verify_development_dataset import _generate_synthetic_v2_like_csv_bytes

    ws = Path(disposable_workspace)
    (ws / "configs" / "ml").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "schema").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "datasets").mkdir(parents=True, exist_ok=True)

    shutil.copy2(_REPO_ROOT / "configs" / "ml" / "development.yaml", ws / "configs" / "ml" / "development.yaml")
    for fn in ("feature_schema.json", "feature_dictionary.csv", "target_schema.json"):
        shutil.copy2(_REPO_ROOT / "data" / "schema" / fn, ws / "data" / "schema" / fn)

    raw_bytes = _generate_synthetic_v2_like_csv_bytes(num_patients=num_patients)
    raw_sha = hashlib.sha256(raw_bytes).hexdigest()
    (ws / "data" / "datasets" / "train.csv").write_bytes(raw_bytes)

    ctx = load_synthetic_research_test_dataset(
        disposable_project_root=ws,
        expected_raw_sha256=raw_sha,
        research_mode_enabled=True,
        synthetic_test_authorized=True,
    )
    meta = {
        "synthetic_num_patients": int(ctx.patient_count),
        "synthetic_num_rows": int(ctx.row_count),
        "synthetic_raw_sha256": raw_sha,
        "synthetic_raw_size_bytes": len(raw_bytes),
        "synthetic_canonical_fingerprint": ctx.canonical_dataset_fingerprint,
        "provenance_mode": ctx.provenance_mode,
        "positive_count": int((ctx.y == 1).sum()),
        "negative_count": int((ctx.y == 0).sum()),
    }
    return ctx, meta


def run_research_training(
    request: ResearchTrainingRequest,
    execution_context: ResearchTrainingExecutionContext,
    *,
    dataset_context: ResearchDatasetContext | None = None,
    budget_tracker: FitBudgetTracker | None = None,
    run_label: str = "principal",
    _phase10_fold_artifact_hook: Any = None,
) -> ResearchTrainingResult:
    """Trusted Phase 8/10 local research training orchestrator (fails closed without active ledger auth)."""
    try:
        # 1. Fail-closed authorization & assignment ledger check FIRST
        auth_diag = validate_training_authorization(execution_context)
        eff_allow = int(auth_diag["effective_predictive_fit_allowance"])

        is_phase10_actual = (
            execution_context.mode == TRAINING_AUTHORIZATION_MODE_ACTUAL
            and execution_context.allow_actual_data is True
            and execution_context.authorization_reference == APPROVED_M1_A22_PHASE10_AUTH_REFERENCE
        )
        is_stage8e_actual = (
            execution_context.mode == TRAINING_AUTHORIZATION_MODE_ACTUAL
            and execution_context.allow_actual_data is True
            and execution_context.authorization_reference in {APPROVED_M1_A20_ACTUAL_AUTH_REFERENCE, APPROVED_M1_A22_PHASE10_AUTH_REFERENCE}
        )
        if _phase10_fold_artifact_hook is not None and not is_phase10_actual:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Fold artifact capture hook is restricted exclusively to authorized Phase 10 execution.",
                stage="authorization",
            )
        allowed_scopes = (ACTUAL_DEV_EXECUTION_SCOPE,) if is_stage8e_actual else (SYNTHETIC_EXECUTION_SCOPE,)

        # 2. Request & active domain validation BEFORE dataset/splits
        vcfg, w_res = validate_training_request(
            request,
            runtime_n_jobs=execution_context.runtime_n_jobs,
            allowed_execution_scopes=allowed_scopes,
        )

        # 3. Trusted loader provenance, strict schema & 5-fold grouped splits
        if is_stage8e_actual:
            verified_ctx, splits, _ = validate_actual_development_dataset_and_splits(
                dataset_context,
                expected_dataset_fingerprint=request.dataset_fingerprint,
            )
        else:
            verified_ctx, splits, _ = validate_synthetic_dataset_and_splits(
                dataset_context,
                expected_dataset_fingerprint=request.dataset_fingerprint,
                max_synthetic_rows=execution_context.max_synthetic_rows,
                max_synthetic_patients=execution_context.max_synthetic_patients,
            )

        # 4. Enforce persistent assignment ledger cap on tracker (never increases allowance)
        tracker = budget_tracker if budget_tracker is not None else FitBudgetTracker(max_fit_attempts=eff_allow)
        tracker.constrain_to_effective_allowance(eff_allow)

        if (
            execution_context.authorization_reference
            in {
                APPROVED_M1_A18_SYNTHETIC_AUTH_REFERENCE,
                APPROVED_M1_A20_ACTUAL_AUTH_REFERENCE,
                APPROVED_M1_A22_PHASE10_AUTH_REFERENCE,
            }
            and eff_allow > 0
        ):
            with predictive_fit_observer(max_permitted_predictive_fits=eff_allow) as fit_obs:
                res = execute_grouped_training_folds(
                    request=request,
                    execution_context=execution_context,
                    validated_config=vcfg,
                    weighting_resolution=w_res,
                    dataset_context=verified_ctx,
                    split_collection=splits,
                    budget_tracker=tracker,
                    run_label=run_label,
                    _internal_fold_artifact_hook=_phase10_fold_artifact_hook,
                )
            res.fit_lifecycle_summary["fit_observer_telemetry"] = fit_obs.to_dict()
            return res

        with predictive_fit_tripwire():
            return execute_grouped_training_folds(
                request=request,
                execution_context=execution_context,
                validated_config=vcfg,
                weighting_resolution=w_res,
                dataset_context=verified_ctx,
                split_collection=splits,
                budget_tracker=tracker,
                run_label=run_label,
            )
    except TrainingPipelineError:
        raise
    except Exception as exc:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            f"Unexpected outer trainer failure ({type(exc).__name__}).",
            stage="training",
        ) from None


def run_nonfitting_orchestration_verification(
    request: ResearchTrainingRequest,
    execution_context: ResearchTrainingExecutionContext,
    *,
    dataset_context: ResearchDatasetContext,
    synthetic_double_predictor: Any,
) -> tuple[ResearchTrainingResult, dict[str, Any]]:
    """Isolated M1-A16 test-only orchestrator returning strictly ineligible simulation-only results."""
    try:
        if execution_context.mode != TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Non-fitting orchestration requires mode='synthetic-nonfitting-validation'.",
                stage="authorization",
                safe_context={"access_state": "REJECTED_BEFORE_ACCESS"},
            )

        auth_diag = validate_training_authorization(
            execution_context, allow_nonfitting_orchestration=True
        )
        ledger_target = execution_context.ledger_path or DEFAULT_ASSIGNMENT_LEDGER_PATH
        snap = load_assignment_ledger(ledger_target)

        vcfg, w_res = validate_training_request(
            request, runtime_n_jobs=execution_context.runtime_n_jobs
        )
        verified_ctx, splits, _ = validate_synthetic_dataset_and_splits(
            dataset_context,
            expected_dataset_fingerprint=request.dataset_fingerprint,
            max_synthetic_rows=execution_context.max_synthetic_rows,
            max_synthetic_patients=execution_context.max_synthetic_patients,
        )

        tracker = FitBudgetTracker(max_fit_attempts=0)
        with predictive_fit_tripwire() as tripwire_telem:
            result = execute_grouped_training_folds(
                request=request,
                execution_context=execution_context,
                validated_config=vcfg,
                weighting_resolution=w_res,
                dataset_context=verified_ctx,
                split_collection=splits,
                budget_tracker=tracker,
                run_label="nonfitting_orchestration",
                _internal_nonfitting_double_predictor=synthetic_double_predictor,
            )

        return result, {
            "auth": auth_diag,
            "ledger_snapshot": snap.to_sanitized_dict(),
            "tripwire_blocked_invocations": tripwire_telem.blocked_invocations,
            "actual_underlying_predictive_fits": tripwire_telem.actual_underlying_predictive_fits,
            "simulation_only_result": True,
            "eligible_for_trained_candidate": False,
        }
    except TrainingPipelineError:
        raise
    except Exception as exc:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            f"Unexpected outer nonfitting orchestration failure ({type(exc).__name__}).",
            stage="training",
        ) from None
