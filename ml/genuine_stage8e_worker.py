"""Authorization-gated genuine Stage 8E (M1-A20) 5-fold actual V2 development training worker."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np

from ml.config import EXPECTED_RAW_TRAIN_SHA256
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.preprocessing import PREPROCESSING_PROTOCOL_VERSION
from ml.research_dataset import (
    EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
    EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
    RESEARCH_DATASET_SCOPE,
    RESEARCH_PROVENANCE_MODE,
)
from ml.stage8e_verification import (
    EXPECTED_STAGE8E_NEGATIVES,
    EXPECTED_STAGE8E_PATIENTS,
    EXPECTED_STAGE8E_POSITIVES,
    EXPECTED_STAGE8E_ROWS,
    EXPECTED_STAGE8E_SPLIT_FINGERPRINT,
    STAGE8E_AUTHORIZATION_REFERENCE,
    create_stage8e_authorization_handle,
    load_stage8e_authorized_research_dataset,
    validate_stage8e_grouped_cv_splits,
)
from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    M1_A20_AUTHORIZATION_REFERENCE,
    load_assignment_ledger,
)
from ml.training_pipeline import run_research_training
from ml.training_results import project_trained_candidate_summary
from ml.training_validation import (
    ACTUAL_DEV_EXECUTION_SCOPE,
    APPROVED_M1_A20_ACTUAL_AUTH_REFERENCE,
    STAGE8E_MAX_RUN_SECONDS,
    TRAINING_AUTHORIZATION_MODE_ACTUAL,
    ResearchTrainingExecutionContext,
    ResearchTrainingRequest,
    TrainingErrorCode,
    TrainingPipelineError,
    validate_training_authorization,
)

FIXED_M1_A20_MODEL_SPECS: dict[str, dict[str, Any]] = {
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
    parser = argparse.ArgumentParser(description="Genuine bounded Stage 8E 5-fold V2 ML worker (M1-A20).")
    parser.add_argument("--model-type", required=True, choices=sorted(FIXED_M1_A20_MODEL_SPECS))
    parser.add_argument("--campaign-id", required=True)
    parser.add_argument("--trial-id", required=True)
    parser.add_argument("--authorization-reference", required=True)
    parser.add_argument("--ledger-path", default=str(DEFAULT_ASSIGNMENT_LEDGER_PATH))
    parser.add_argument("--max-run-seconds", type=float, default=STAGE8E_MAX_RUN_SECONDS)
    parser.add_argument("--result-json-path", required=True)
    args = parser.parse_args(argv)

    spec = FIXED_M1_A20_MODEL_SPECS[args.model_type]
    if args.trial_id != spec["trial_id"]:
        return 2
    if args.authorization_reference != APPROVED_M1_A20_ACTUAL_AUTH_REFERENCE:
        return 3

    ledger_path = Path(args.ledger_path).resolve(strict=False)
    exec_ctx = ResearchTrainingExecutionContext(
        mode=TRAINING_AUTHORIZATION_MODE_ACTUAL,
        authorized=True,
        authorization_reference=args.authorization_reference,
        allow_actual_data=True,
        runtime_n_jobs=spec["runtime_n_jobs"],
        max_fit_attempts=15,
        max_run_seconds=min(float(args.max_run_seconds), STAGE8E_MAX_RUN_SECONDS),
        cpu_only=True,
        ledger_path=ledger_path,
    )

    handle = None
    try:
        auth_diag = validate_training_authorization(exec_ctx, allow_nonfitting_orchestration=False)
        if int(auth_diag["effective_predictive_fit_allowance"]) < 5:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Insufficient Stage 8E allowance for 5-fold model execution.",
                stage="authorization",
            )

        handle = create_stage8e_authorization_handle(authorization_reference=STAGE8E_AUTHORIZATION_REFERENCE)
        access_telem: dict[str, Any] = {}
        ctx = load_stage8e_authorized_research_dataset(
            research_mode_enabled=True,
            stage8e_data_authorized=True,
            authorization_reference=STAGE8E_AUTHORIZATION_REFERENCE,
            authorization_handle=handle,
            verification_pass_label=f"STAGE8E_{args.model_type.upper()}_PASS",
            access_telemetry=access_telem,
        )
        splits, split_diag = validate_stage8e_grouped_cv_splits(ctx)
        rep = ctx.validation_report
        if (
            ctx.raw_source_sha256 != EXPECTED_RAW_TRAIN_SHA256
            or ctx.raw_source_size_bytes != EXPECTED_ACTUAL_TRAIN_SIZE_BYTES
            or ctx.canonical_dataset_fingerprint != EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT
            or ctx.row_count != EXPECTED_STAGE8E_ROWS
            or ctx.patient_count != EXPECTED_STAGE8E_PATIENTS
            or rep.target_distribution != {"positive_1": EXPECTED_STAGE8E_POSITIVES, "negative_0": EXPECTED_STAGE8E_NEGATIVES}
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.DATASET_PROVENANCE_MISMATCH,
                "Actual V2 dataset identity disagreed with approved Stage 8E baseline.",
                stage="dataset_validation",
            )

        y_arr = ctx.y.to_numpy(dtype=np.int64, copy=False)
        fold_class_imbalance = []
        for f in splits.folds:
            y_tr = y_arr[f.train_indices]
            tr_pos = int(np.sum(y_tr == 1))
            tr_neg = int(len(y_tr) - tr_pos)
            fold_class_imbalance.append(
                {
                    "fold_id": int(f.fold_id),
                    "train_rows": int(len(y_tr)),
                    "train_positive_count": tr_pos,
                    "train_negative_count": tr_neg,
                    "train_prevalence": float(tr_pos / len(y_tr)),
                    "training_ratio_neg_over_pos": float(tr_neg / tr_pos),
                    "derived_from_training_labels_only": True,
                }
            )

        req = ResearchTrainingRequest(
            campaign_id=args.campaign_id,
            trial_id=args.trial_id,
            model_type=args.model_type,
            hyperparameters=dict(spec["hyperparameters"]),
            weighting_policy=spec["weighting_policy"],
            dataset_fingerprint=ctx.canonical_dataset_fingerprint,
            execution_scope=ACTUAL_DEV_EXECUTION_SCOPE,
        )
        result = run_research_training(
            req,
            exec_ctx,
            dataset_context=ctx,
            run_label="principal",
        )
        if result.split_fingerprint != EXPECTED_STAGE8E_SPLIT_FINGERPRINT:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_GROUPED_SPLIT,
                "Split fingerprint disagreed with approved Stage 8E split identity.",
                stage="split_validation",
            )

        candidate_proj = project_trained_candidate_summary(result)
        ledger_after = load_assignment_ledger(
            ledger_path,
            expected_authorization_reference=M1_A20_AUTHORIZATION_REFERENCE,
        )
        expected_exec_id = f"{args.campaign_id}__{args.trial_id}__principal"
        owned_reservations = {
            rid: dict(rinfo)
            for rid, rinfo in ledger_after.reservations.items()
            if rinfo.get("execution_id") == expected_exec_id
        }

        handle.close(reason=f"STAGE8E_{args.model_type.upper()}_COMPLETED")
        post_closure_handle_denied = False
        try:
            load_stage8e_authorized_research_dataset(
                research_mode_enabled=True,
                stage8e_data_authorized=True,
                authorization_reference=STAGE8E_AUTHORIZATION_REFERENCE,
                authorization_handle=handle,
            )
        except DataPipelineError as exc:
            if exc.code == DataErrorCode.DATA_ACCESS_DENIED:
                post_closure_handle_denied = True

        payload = {
            "worker_module": "ml.genuine_stage8e_worker",
            "model_type": args.model_type,
            "execution_id": expected_exec_id,
            "authorization_verified_allowance_before": int(auth_diag["effective_predictive_fit_allowance"]),
            "dataset_identity": {
                "path": "data/datasets/train.csv",
                "raw_sha256": ctx.raw_source_sha256,
                "raw_size_bytes": ctx.raw_source_size_bytes,
                "canonical_fingerprint": ctx.canonical_dataset_fingerprint,
                "provenance_mode": RESEARCH_PROVENANCE_MODE,
                "dataset_scope": RESEARCH_DATASET_SCOPE,
                "row_count": ctx.row_count,
                "patient_count": ctx.patient_count,
                "positive_count": rep.target_distribution["positive_1"],
                "negative_count": rep.target_distribution["negative_0"],
                "split_fingerprint": result.split_fingerprint,
                "cv_protocol_version": result.cv_protocol_version,
                "preprocessing_protocol_version": PREPROCESSING_PROTOCOL_VERSION,
                "schema_and_config_identities": rep.schema_and_config_identities,
                "split_validation": split_diag,
            },
            "worker_handle_lifecycle": {
                "final_state": handle.state,
                "closed_reason": handle.closed_reason,
                "post_closure_handle_denied": post_closure_handle_denied,
                "access_telemetry": access_telem,
            },
            "fold_training_class_imbalance": fold_class_imbalance,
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
    finally:
        if handle is not None and handle.state != "CLOSED":
            handle.close(reason="STAGE8E_WORKER_FINALLY_CLEANUP")


if __name__ == "__main__":
    raise SystemExit(main())
