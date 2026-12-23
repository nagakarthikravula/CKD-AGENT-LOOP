"""Phase 8 M1-A16 Non-Fitting Verification CLI (default fail-closed, 0 predictive fits).

- `--mode actual-research` is ALWAYS rejected before touching any filesystem path (exit 1).
- `--mode synthetic-research` is REJECTED under M1-A16 (`0` predictive fits authorized, exit 1).
- `--mode synthetic-nonfitting-validation` runs bounded simulation orchestration under `predictive_fit_tripwire`.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ml.training_pipeline import (  # noqa: E402
    build_synthetic_research_fixture_context,
    run_nonfitting_orchestration_verification,
    run_research_training,
)
from ml.training_validation import (  # noqa: E402
    APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
    TRAINING_AUTHORIZATION_MODE_ACTUAL,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
    ResearchTrainingExecutionContext,
    ResearchTrainingRequest,
    TrainingErrorCode,
    TrainingPipelineError,
)


def principal_synthetic_configs(dataset_fingerprint: str) -> list[ResearchTrainingRequest]:
    return [
        ResearchTrainingRequest(
            campaign_id="cmp_m1a16_syn",
            trial_id="trial_logreg_balanced",
            model_type="logistic_regression",
            hyperparameters={"C": 1.0, "penalty": "l2"},
            weighting_policy="balanced",
            dataset_fingerprint=dataset_fingerprint,
        ),
        ResearchTrainingRequest(
            campaign_id="cmp_m1a16_syn",
            trial_id="trial_rf_balanced_sub",
            model_type="random_forest",
            hyperparameters={
                "n_estimators": 100,
                "max_depth": 4,
                "min_samples_split": 2,
                "min_samples_leaf": 1,
                "max_features": "sqrt",
            },
            weighting_policy="balanced_subsample",
            dataset_fingerprint=dataset_fingerprint,
        ),
        ResearchTrainingRequest(
            campaign_id="cmp_m1a16_syn",
            trial_id="trial_xgb_fixed_spw2",
            model_type="xgboost",
            hyperparameters={
                "n_estimators": 100,
                "max_depth": 2,
                "learning_rate": 0.1,
                "subsample": 0.8,
                "colsample_bytree": 0.8,
                "min_child_weight": 1,
                "reg_lambda": 1.0,
                "scale_pos_weight": 2,
            },
            weighting_policy="fixed_scale_pos_weight",
            dataset_fingerprint=dataset_fingerprint,
        ),
    ]


def _handcrafted_nonfitting_double(fid: int, X_ho_t: Any, ho_idx: np.ndarray) -> tuple[tuple[int, int], np.ndarray, np.ndarray]:
    p1 = np.clip(0.25 + 0.50 * (((ho_idx + fid) % 5) / 4.0), 0.05, 0.95)
    proba = np.column_stack([1.0 - p1, p1]).astype(np.float64)
    preds = (p1 >= 0.5).astype(np.int64)
    return (0, 1), proba, preds


def run_cli(argv: list[str] | None = None) -> tuple[int, dict[str, Any]]:
    parser = argparse.ArgumentParser(description="Phase 8 M1-A16 zero-fit verification CLI.")
    parser.add_argument(
        "--mode",
        choices=[
            TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
            TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
            TRAINING_AUTHORIZATION_MODE_ACTUAL,
        ],
        default=TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
    )
    parser.add_argument("--authorize-synthetic", action="store_true")
    parser.add_argument("--authorization-reference", default=None)
    parser.add_argument("--num-patients", type=int, default=40)
    args = parser.parse_args(argv)

    def _ctx_for(model_type: str) -> ResearchTrainingExecutionContext:
        return ResearchTrainingExecutionContext(
            mode=args.mode,
            authorized=bool(args.authorize_synthetic),
            authorization_reference=args.authorization_reference,
            allow_actual_data=False,
            runtime_n_jobs=None if model_type == "logistic_regression" else 1,
        )

    safe_mode = (
        args.mode
        if args.mode in {TRAINING_AUTHORIZATION_MODE_ACTUAL, TRAINING_AUTHORIZATION_MODE_SYNTHETIC, TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING}
        else "<UNSUPPORTED>"
    )

    if args.mode in {TRAINING_AUTHORIZATION_MODE_ACTUAL, TRAINING_AUTHORIZATION_MODE_SYNTHETIC}:
        try:
            dummy_req = principal_synthetic_configs("0" * 64)[0]
            run_research_training(dummy_req, _ctx_for("logistic_regression"), dataset_context=None)
        except TrainingPipelineError as exc:
            return 1, {
                "status": "BLOCKED_OR_FAILED",
                "mode": safe_mode,
                "actual_dataset_access_attempted": False,
                "actual_dataset_access_state": "REJECTED_BEFORE_ACCESS",
                "error": exc.to_dict(),
            }
        except Exception as exc:
            sanitized = TrainingPipelineError(TrainingErrorCode.INVALID_TRAINING_REQUEST, type(exc).__name__, stage="training")
            return 1, {
                "status": "BLOCKED_OR_FAILED",
                "mode": safe_mode,
                "actual_dataset_access_attempted": False,
                "actual_dataset_access_state": "REJECTED_BEFORE_ACCESS",
                "error": sanitized.to_dict(),
            }
        raise RuntimeError("Predictive mode unexpectedly permitted under M1-A16.")

    try:
        with tempfile.TemporaryDirectory(prefix="ckd_p8_a16_cli_") as tmp:
            syn_ctx, syn_meta = build_synthetic_research_fixture_context(Path(tmp), num_patients=args.num_patients)
            requests = principal_synthetic_configs(syn_ctx.canonical_dataset_fingerprint)
            runs = []
            for r in requests:
                res, diag = run_nonfitting_orchestration_verification(
                    r,
                    _ctx_for(r.model_type),
                    dataset_context=syn_ctx,
                    synthetic_double_predictor=_handcrafted_nonfitting_double,
                )
                runs.append({"result": res.to_sanitized_dict(), "diagnostics": diag})
            return 0, {
                "status": "SIMULATION_ONLY",
                "eligible_for_trained_candidate": False,
                "mode": args.mode,
                "authorization_reference": APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
                "actual_dataset_access_attempted": False,
                "actual_dataset_access_state": "REJECTED_BEFORE_ACCESS",
                "predictive_fits_executed": 0,
                "synthetic_fixture": syn_meta,
                "nonfitting_runs": runs,
            }
    except TrainingPipelineError as exc:
        return 1, {
            "status": "BLOCKED_OR_FAILED",
            "mode": safe_mode,
            "actual_dataset_access_attempted": False,
            "actual_dataset_access_state": "REJECTED_BEFORE_ACCESS",
            "error": exc.to_dict(),
        }
    except Exception as exc:
        sanitized = TrainingPipelineError(TrainingErrorCode.INVALID_TRAINING_REQUEST, type(exc).__name__, stage="training")
        return 1, {
            "status": "BLOCKED_OR_FAILED",
            "mode": safe_mode,
            "actual_dataset_access_attempted": False,
            "actual_dataset_access_state": "REJECTED_BEFORE_ACCESS",
            "error": sanitized.to_dict(),
        }


def main() -> int:
    rc, payload = run_cli()
    print(json.dumps(payload, indent=2))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
