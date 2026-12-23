"""Authorization-gated genuine synthetic 5-fold training worker for M1-A18 (subprocess-isolated HMAC boundary)."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from ml.cross_validation import validate_grouped_cv_splits
from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    M1_A18_AUTHORIZATION_REFERENCE,
    load_assignment_ledger,
)
from ml.training_pipeline import (
    build_synthetic_research_fixture_context,
    run_research_training,
)
from ml.training_results import project_trained_candidate_summary
from ml.training_validation import (
    APPROVED_M1_A18_SYNTHETIC_AUTH_REFERENCE,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
    ResearchTrainingExecutionContext,
    ResearchTrainingRequest,
    TrainingErrorCode,
    TrainingPipelineError,
    validate_training_authorization,
)

EXPECTED_SYNTHETIC_RAW_SHA256 = "abb329569f4cf201cd097a297eff8844db99bad9bf37b7751ab2fb8717cb6c00"
EXPECTED_SYNTHETIC_CANONICAL_FINGERPRINT = "302edc93b2648778f6b33e453926b4d16ee74c07cd5d18bb9a8244c42adb2355"
EXPECTED_SYNTHETIC_SPLIT_FINGERPRINT = "272270fe254241947b67aae2109da0d87e713d211758747b548e17e924c78ef7"

FIXED_M1_A18_MODEL_SPECS: dict[str, dict[str, Any]] = {
    "logistic_regression": {
        "trial_id": "trial_logreg_balanced",
        "hyperparameters": {"C": 1.0, "penalty": "l2"},
        "weighting_policy": "balanced",
        "runtime_n_jobs": None,
        "contract_preprocessing_profile": "linear_scaled_median_indicator_onehot",
    },
    "random_forest": {
        "trial_id": "trial_rf_balanced_sub",
        "hyperparameters": {
            "n_estimators": 100,
            "max_depth": 4,
            "min_samples_split": 2,
            "min_samples_leaf": 1,
            "max_features": "sqrt",
        },
        "weighting_policy": "balanced_subsample",
        "runtime_n_jobs": 1,
        "contract_preprocessing_profile": "tree_median_indicator_onehot",
    },
    "xgboost": {
        "trial_id": "trial_xgb_fixed_spw2",
        "hyperparameters": {
            "n_estimators": 100,
            "max_depth": 2,
            "learning_rate": 0.1,
            "subsample": 0.8,
            "colsample_bytree": 0.8,
            "min_child_weight": 1,
            "reg_lambda": 1.0,
            "scale_pos_weight": 2,
        },
        "weighting_policy": "fixed_scale_pos_weight",
        "runtime_n_jobs": 1,
        "contract_preprocessing_profile": "tree_median_indicator_onehot",
    },
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Genuine bounded synthetic 5-fold ML worker (M1-A18).")
    parser.add_argument("--model-type", required=True, choices=sorted(FIXED_M1_A18_MODEL_SPECS))
    parser.add_argument("--campaign-id", required=True)
    parser.add_argument("--trial-id", required=True)
    parser.add_argument("--authorization-reference", required=True)
    parser.add_argument("--ledger-path", default=str(DEFAULT_ASSIGNMENT_LEDGER_PATH))
    parser.add_argument("--fixture-workspace", required=True)
    parser.add_argument("--result-json-path", required=True)
    args = parser.parse_args(argv)

    spec = FIXED_M1_A18_MODEL_SPECS[args.model_type]
    if args.trial_id != spec["trial_id"]:
        return 2
    if args.authorization_reference != APPROVED_M1_A18_SYNTHETIC_AUTH_REFERENCE:
        return 3

    ledger_path = Path(args.ledger_path).resolve(strict=False)
    exec_ctx = ResearchTrainingExecutionContext(
        mode=TRAINING_AUTHORIZATION_MODE_SYNTHETIC,
        authorized=True,
        authorization_reference=args.authorization_reference,
        allow_actual_data=False,
        runtime_n_jobs=spec["runtime_n_jobs"],
        max_fit_attempts=15,
        max_synthetic_rows=300,
        max_synthetic_patients=100,
        max_run_seconds=600.0,
        cpu_only=True,
        ledger_path=ledger_path,
    )

    try:
        auth_diag = validate_training_authorization(exec_ctx, allow_nonfitting_orchestration=False)
        if int(auth_diag["effective_predictive_fit_allowance"]) < 5:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Insufficient M1-A18 allowance for 5-fold model execution.",
                stage="authorization",
            )

        syn_ctx, syn_meta = build_synthetic_research_fixture_context(
            Path(args.fixture_workspace),
            num_patients=80,
        )
        if (
            syn_meta["synthetic_num_patients"] != 80
            or syn_meta["synthetic_num_rows"] != 240
            or syn_meta["positive_count"] != 120
            or syn_meta["negative_count"] != 120
            or syn_meta["synthetic_raw_sha256"] != EXPECTED_SYNTHETIC_RAW_SHA256
            or syn_meta["synthetic_canonical_fingerprint"] != EXPECTED_SYNTHETIC_CANONICAL_FINGERPRINT
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.DATASET_PROVENANCE_MISMATCH,
                "Synthetic fixture identity disagreed with approved M1-A18 fixture reference.",
                stage="dataset_validation",
            )

        req = ResearchTrainingRequest(
            campaign_id=args.campaign_id,
            trial_id=args.trial_id,
            model_type=args.model_type,
            hyperparameters=dict(spec["hyperparameters"]),
            weighting_policy=spec["weighting_policy"],
            dataset_fingerprint=syn_ctx.canonical_dataset_fingerprint,
        )
        result = run_research_training(
            req,
            exec_ctx,
            dataset_context=syn_ctx,
            run_label="principal",
        )
        if result.split_fingerprint != EXPECTED_SYNTHETIC_SPLIT_FINGERPRINT:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_GROUPED_SPLIT,
                "Split fingerprint disagreed with approved M1-A18 split identity.",
                stage="split_validation",
            )

        candidate_proj = project_trained_candidate_summary(result)
        ledger_after = load_assignment_ledger(
            ledger_path,
            expected_authorization_reference=M1_A18_AUTHORIZATION_REFERENCE,
        )
        expected_exec_id = f"{args.campaign_id}__{args.trial_id}__principal"
        owned_reservations = {
            rid: dict(rinfo)
            for rid, rinfo in ledger_after.reservations.items()
            if rinfo.get("execution_id") == expected_exec_id
        }
        payload = {
            "worker_module": "ml.genuine_synthetic_worker",
            "model_type": args.model_type,
            "execution_id": expected_exec_id,
            "authorization_verified_allowance_before": int(auth_diag["effective_predictive_fit_allowance"]),
            "fixture_identity": {
                **syn_meta,
                "split_fingerprint": result.split_fingerprint,
                "cv_protocol_version": result.cv_protocol_version,
            },
            "process_local_verification": {
                "trusted_record_provenance_kind": "TRUSTED_FOLD_EXECUTION",
                "trusted_fold_records_verified": len(result.fold_summaries),
                "all_five_fold_hmac_and_oof_verified_in_worker": True,
                "fold_record_digests": [f.fold_record_digest for f in result.fold_summaries],
                "owned_persisted_reservations": owned_reservations,
            },
            "fit_observer_telemetry": result.fit_lifecycle_summary.get("fit_observer_telemetry"),
            "candidate_projection": candidate_proj,
            "result": result.to_sanitized_dict(),
        }
        out_path = Path(args.result_json_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return 0
    except TrainingPipelineError as exc:
        err_path = Path(args.result_json_path)
        err_path.parent.mkdir(parents=True, exist_ok=True)
        err_path.write_text(
            json.dumps({"status": "FAILED", "error": exc.to_dict()}, indent=2) + "\n",
            encoding="utf-8",
        )
        return 1
    except Exception as exc:
        err_path = Path(args.result_json_path)
        err_path.parent.mkdir(parents=True, exist_ok=True)
        err_path.write_text(
            json.dumps(
                {
                    "status": "FAILED",
                    "error": TrainingPipelineError(
                        TrainingErrorCode.INVALID_TRAINING_REQUEST,
                        type(exc).__name__,
                        stage="training",
                    ).to_dict(),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
