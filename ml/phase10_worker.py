"""Authorization-gated Phase 10 (M1-A22) per-model-family worker.

Sequentially executes for ONE primary model family:
1. 5 canonical CV reproduction folds (via `run_research_training` with genuine `TrustedFoldPredictionRecord`).
2. Immediate serialization + trusted bounded-byte reload verification of each of the 5 CV fold pipelines.
3. Exact 21,000-row OOF assembly, M8-64 full-precision comparison against M1-A20, landmark {0,6,12}, and 10-bin calibration diagnostics.
4. Stops BEFORE full-development refit if any material unexplained reproduction mismatch occurs.
5. 1 fresh FULL_DEVELOPMENT_REFIT on all 21,000 rows (ZERO held-out prediction record issued!).
6. Serialization + trusted reload `SERIALIZATION_INFERENCE_CORRESPONDENCE_ONLY` check of the full-dev pipeline.
7. Genuine local MLflow logging (`ckd-agent-loop-v2-dev`) and retrieval verification via `MlflowClient`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import time
from pathlib import Path
from typing import Any

import numpy as np

from ml.config import EXPECTED_RAW_TRAIN_SHA256
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.metric_validation import (
    APPROVED_DECISION_THRESHOLD,
    DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
    derive_binary_predictions_from_probabilities,
    extract_positive_class_probabilities,
    validate_binary_class_labels,
)
from ml.metrics import evaluate_binary_predictions
from ml.model_configuration import validate_model_configuration
from ml.model_factory import (
    assert_estimator_unfitted,
    build_model_pipeline,
    compute_independent_fold_resolved_fingerprint,
    verify_effective_pipeline_configuration,
)
from ml.model_weighting import resolve_model_weighting, validate_active_development_weighting
from ml.phase9_baselines import compute_landmark_diagnostics, compute_reliability_bins
from ml.phase10_artifacts import (
    DEFAULT_ARTIFACTS_ROOT,
    EXECUTION_PURPOSE_CV_REPRODUCTION,
    EXECUTION_PURPOSE_FULL_DEV_REFIT,
    EXPECTED_PHASE10_SPLIT_FINGERPRINT,
    FULL_DEV_ARTIFACT_STATUS,
    FULL_DEV_CV_REF_LABEL,
    PHASE10_AUTHORIZATION_REFERENCE,
    PRIMARY_MODEL_IDS,
    create_phase10_authorization_handle,
    load_phase10_authorized_research_dataset,
    serialize_stage_verify_and_publish_artifact,
    validate_phase10_grouped_cv_splits,
)
from ml.phase10_mlflow import (
    DEFAULT_EXPERIMENT_NAME,
    DEFAULT_MLRUNS_DIR,
    ensure_local_experiment,
    finish_local_run,
    start_local_run,
    verify_mlflow_runs_retrieval,
)
from ml.preprocessing import PREPROCESSING_PROTOCOL_VERSION, validate_preprocessing_input_frame
from ml.research_dataset import (
    EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
    EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
)
from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    finalize_ledger_reservation,
    load_assignment_ledger,
    predictive_fit_observer,
    reserve_fit_in_ledger,
)
from ml.training_pipeline import run_research_training
from ml.training_validation import (
    ACTUAL_DEV_EXECUTION_SCOPE,
    PHASE10_MAX_RUN_SECONDS,
    TRAINING_AUTHORIZATION_MODE_ACTUAL,
    ResearchTrainingExecutionContext,
    ResearchTrainingRequest,
    TrainingErrorCode,
    TrainingPipelineError,
    validate_training_authorization,
)

# Exact M1-A20 primary model specs & full-precision historical references (predeclared tolerances)
PHASE10_CAMPAIGN_ID = "cmp_m1a22_p10"
PHASE10_RUN_ID = "run_m1a22_phase10"
M8_64_AGGREGATE_TOLERANCE = 1e-12
M8_64_MATERIAL_MISMATCH_THRESHOLD = 1e-6

FIXED_PHASE10_MODEL_SPECS: dict[str, dict[str, Any]] = {
    "logistic_regression": {
        "trial_id": "trial_logreg_balanced",
        "experiment_id": "exp_p10_logistic_regression",
        "hyperparameters": {"C": 1.0, "penalty": "l2"},
        "weighting_policy": "balanced",
        "runtime_n_jobs": None,
        "contract_preprocessing_profile": "linear_scaled_median_indicator_onehot",
        "historical_m1_a20_config_fp": "97f429e154e2bb019650d80263fb0c11d1bab2c70233deed2569c84d0f2ae010",
        "historical_m1_a20_fold_fp": "1a5e089ccaa546fab7739d803616ce233a728a2e3b0ed55708df5a3ac4f3cb80",
        "historical_m1_a20_eff_sha": "881d60c96667a53d0d8cdfb9aae0ec113ae68163f78851347ae5454fab05962e",
        "historical_m1_a20_pooled": {
            "auroc": 0.7912530900209851,
            "average_precision": 0.5503122064328347,
            "accuracy": 0.7206190476190476,
            "precision": 0.4645381120646138,
            "recall": 0.6938737040527804,
            "specificity": 0.7296591271105448,
            "f1": 0.5565046488774662,
            "balanced_accuracy": 0.7117664155816625,
            "brier_score": 0.18654068743293506,
            "expected_calibration_error": 0.18378632989212673,
            "maximum_calibration_error": 0.2584427748428321,
        },
        "historical_m1_a20_cm": {"tn": 11452, "fp": 4243, "fn": 1624, "tp": 3681},
    },
    "random_forest": {
        "trial_id": "trial_rf_balanced_sub",
        "experiment_id": "exp_p10_random_forest",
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
        "historical_m1_a20_config_fp": "0d67796e436e5847881f949aa7173a560d87211c50100aec07aa2160967f5903",
        "historical_m1_a20_fold_fp": "0dc0571b8ea06597a8d865a78bf5f48ebde880c3c98abaa7b2807c31ad2eb734",
        "historical_m1_a20_eff_sha": "498df602bffd8792afe7d7212f31e3bf02613751d64bcbf2c055f445b285ad06",
        "historical_m1_a20_pooled": {
            "auroc": 0.7998273581667982,
            "average_precision": 0.5580110739460835,
            "accuracy": 0.6595238095238095,
            "precision": 0.411527764457658,
            "recall": 0.8088595664467484,
            "specificity": 0.6090474673462887,
            "f1": 0.5455123315535215,
            "balanced_accuracy": 0.7089535168965185,
            "brier_score": 0.18812617824609137,
            "expected_calibration_error": 0.18913336266926153,
            "maximum_calibration_error": 0.28790648264368274,
        },
        "historical_m1_a20_cm": {"tn": 9559, "fp": 6136, "fn": 1014, "tp": 4291},
    },
    "xgboost": {
        "trial_id": "trial_xgb_fixed_spw2",
        "experiment_id": "exp_p10_xgboost",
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
        "historical_m1_a20_config_fp": "63527a38f8d530f0a8016183ac6acc7997793211c048a5485716df553dddc899",
        "historical_m1_a20_fold_fp": "0d76999fa8f97895dc914d8a147f1002ada61678102eb3b2e264c4f5b3d22942",
        "historical_m1_a20_eff_sha": "9a18630984c8c4bd5eb22d7c13161632abbdbf89225d6b7b3fccc73a8cb3735c",
        "historical_m1_a20_pooled": {
            "auroc": 0.8216255919944249,
            "average_precision": 0.5828022921571407,
            "accuracy": 0.7644761904761905,
            "precision": 0.5279638572986447,
            "recall": 0.6388312912346843,
            "specificity": 0.8069448869066582,
            "f1": 0.5781303309450699,
            "balanced_accuracy": 0.7228880890706713,
            "brier_score": 0.155572092749183,
            "expected_calibration_error": 0.10557737494066602,
            "maximum_calibration_error": 0.16281851765951272,
        },
        "historical_m1_a20_cm": {"tn": 12665, "fp": 3030, "fn": 1916, "tp": 3389},
    },
}


def _evaluate_m8_64_comparison(
    *,
    model_type: str,
    spec: dict[str, Any],
    result_dict: dict[str, Any],
) -> dict[str, Any]:
    po = result_dict["pooled_oof_evaluation"]
    pm = po["metrics"]
    cs = po["calibration_summary"]
    cm = po["confusion_matrix"]
    hist_p = spec["historical_m1_a20_pooled"]
    hist_cm = spec["historical_m1_a20_cm"]

    repro_vals = {
        "auroc": float(pm["auroc"]),
        "average_precision": float(pm["average_precision"]),
        "accuracy": float(pm["accuracy"]),
        "precision": float(pm["precision"]),
        "recall": float(pm["recall"]),
        "specificity": float(pm["specificity"]),
        "f1": float(pm["f1"]),
        "balanced_accuracy": float(pm["balanced_accuracy"]),
        "brier_score": float(pm["brier_score"]),
        "expected_calibration_error": float(cs["expected_calibration_error"]),
        "maximum_calibration_error": float(cs["maximum_calibration_error"]),
    }
    abs_diffs = {k: abs(repro_vals[k] - float(hist_p[k])) for k in hist_p}
    max_abs_diff = max(abs_diffs.values())
    cm_exact = (dict(cm) == dict(hist_cm))

    cfg_match = result_dict["validated_config_fingerprint"] == spec["historical_m1_a20_config_fp"]
    eff_match = result_dict["effective_config_sha256"] == spec["historical_m1_a20_eff_sha"]
    fold_fps = [f["fold_resolved_fingerprint"] for f in result_dict["fold_summaries"]]
    fold_fp_match = all(fp == spec["historical_m1_a20_fold_fp"] for fp in fold_fps)

    if not cfg_match or not eff_match or not fold_fp_match or max_abs_diff > M8_64_MATERIAL_MISMATCH_THRESHOLD or not cm_exact:
        disposition = "M8_64_REPEAT_MISMATCH"
        material_mismatch = True
    elif max_abs_diff <= M8_64_AGGREGATE_TOLERANCE and cm_exact:
        # M1-A20 did not persist raw prediction arrays or unkeyed prediction digests
        disposition = "M8_64_AGGREGATE_REPRODUCTION_VERIFIED_PREDICTION_LEVEL_UNAVAILABLE"
        material_mismatch = False
    else:
        disposition = "M8_64_NUMERICAL_REPEAT_VERIFIED_WITH_APPROVED_TOLERANCE"
        material_mismatch = False

    return {
        "model_type": model_type,
        "disposition": disposition,
        "material_mismatch": material_mismatch,
        "predeclared_exact_tolerance": M8_64_AGGREGATE_TOLERANCE,
        "predeclared_material_mismatch_threshold": M8_64_MATERIAL_MISMATCH_THRESHOLD,
        "config_fingerprint_match": cfg_match,
        "effective_config_sha256_match": eff_match,
        "fold_resolved_fingerprint_match": fold_fp_match,
        "confusion_matrix_exact_match": cm_exact,
        "historical_cm": dict(hist_cm),
        "reproduced_cm": dict(cm),
        "historical_pooled_metrics": dict(hist_p),
        "reproduced_pooled_metrics": repro_vals,
        "abs_diffs": abs_diffs,
        "max_abs_diff": max_abs_diff,
        "historical_prediction_arrays_available": False,
        "historical_prediction_digests_comparable": False,
        "note": (
            "M1-A20 deliberately excluded row-level prediction arrays and unkeyed prediction digests; "
            "fold_record_digests included process-local reservation/capability IDs."
        ),
    }


def _extract_feature_and_target_identities(ctx: Any) -> tuple[str, str]:
    ids = getattr(ctx.validation_report, "schema_and_config_identities", {}) or {}
    f_id = str(ids.get("feature_schema_sha256", ids.get("feature_schema_version", "feature_schema_v2")))
    t_id = str(ids.get("target_schema_sha256", getattr(ctx, "target_schema_identity", "target_schema_v2")))
    return f_id, t_id


def _run_model_family(args: argparse.Namespace) -> int:
    model_type = args.model_type
    spec = FIXED_PHASE10_MODEL_SPECS[model_type]
    if args.trial_id != spec["trial_id"]:
        return 2
    if args.authorization_reference != PHASE10_AUTHORIZATION_REFERENCE:
        return 3

    ledger_path = Path(args.ledger_path).resolve(strict=False)
    artifacts_root = Path(args.artifacts_root).resolve(strict=False)
    mlruns_dir = Path(args.mlruns_dir).resolve(strict=False)
    campaign_parent_run_id = args.mlflow_campaign_parent_run_id

    exec_ctx = ResearchTrainingExecutionContext(
        mode=TRAINING_AUTHORIZATION_MODE_ACTUAL,
        authorized=True,
        authorization_reference=PHASE10_AUTHORIZATION_REFERENCE,
        allow_actual_data=True,
        runtime_n_jobs=spec["runtime_n_jobs"],
        max_fit_attempts=18,
        max_run_seconds=min(float(args.max_run_seconds), PHASE10_MAX_RUN_SECONDS),
        cpu_only=True,
        ledger_path=ledger_path,
    )

    handle = None
    tracking_uri, exp_id = ensure_local_experiment(mlruns_dir=mlruns_dir, experiment_name=DEFAULT_EXPERIMENT_NAME)
    expected_mlflow_runs: list[dict[str, Any]] = []
    model_group_client = None
    model_group_run_id = None

    try:
        auth_diag = validate_training_authorization(exec_ctx, allow_nonfitting_orchestration=False)
        if int(auth_diag["effective_predictive_fit_allowance"]) < 6:
            raise TrainingPipelineError(
                TrainingErrorCode.AUTHORIZATION_DENIED,
                "Insufficient Phase 10 allowance for 5 CV reproduction + 1 full-dev refit.",
                stage="authorization",
            )

        handle = create_phase10_authorization_handle(authorization_reference=PHASE10_AUTHORIZATION_REFERENCE)
        access_telem: dict[str, Any] = {}
        ctx = load_phase10_authorized_research_dataset(
            research_mode_enabled=True,
            phase10_data_authorized=True,
            authorization_reference=PHASE10_AUTHORIZATION_REFERENCE,
            authorization_handle=handle,
            verification_pass_label=f"PHASE10_{model_type.upper()}",
            access_telemetry=access_telem,
        )
        splits, split_diag = validate_phase10_grouped_cv_splits(ctx)
        feature_schema_id, target_schema_id = _extract_feature_and_target_identities(ctx)
        y_all = ctx.y.to_numpy(dtype=np.int64, copy=True)
        prediction_months = ctx.metadata["prediction_month"].to_numpy(dtype=np.int64, copy=True)

        # Start provisional MLflow model-family grouping run (DEC-15 OPEN)
        model_group_client, model_group_run_id = start_local_run(
            tracking_uri=tracking_uri,
            experiment_id=exp_id,
            run_name=f"phase10_model_{model_type}",
            tags={
                "mlflow.parentRunId": campaign_parent_run_id,
                "ckd.run_role": "MODEL_FAMILY_GROUPING",
                "ckd.dec15_status": "OPEN_PROVISIONAL_LOCAL_HIERARCHY",
                "ckd.model_type": model_type,
                "ckd.campaign_id": PHASE10_CAMPAIGN_ID,
                "ckd.trial_id": spec["trial_id"],
                "ckd.run_id": PHASE10_RUN_ID,
                "ckd.experiment_id": spec["experiment_id"],
                "ckd.authorization_reference": PHASE10_AUTHORIZATION_REFERENCE,
                "ckd.dataset_fingerprint": ctx.canonical_dataset_fingerprint,
                "ckd.split_fingerprint": splits.split_fingerprint,
                "ckd.production_lineage_eligible": "false",
            },
            params={
                "model_type": model_type,
                "weighting_policy": spec["weighting_policy"],
                "preprocessing_profile": spec["contract_preprocessing_profile"],
                "cv_protocol_version": "v2-sgkf5-dev-1.0",
                "preprocessing_protocol_version": PREPROCESSING_PROTOCOL_VERSION,
                "metric_definition_protocol_version": "m1-metrics-v1",
                "dataset_canonical_fingerprint": ctx.canonical_dataset_fingerprint,
                "raw_dataset_sha256": ctx.raw_source_sha256,
                "split_fingerprint": splits.split_fingerprint,
                "feature_schema_identity": feature_schema_id,
                "target_schema_identity": target_schema_id,
                **{f"hp.{k}": v for k, v in spec["hyperparameters"].items()},
            },
        )

        # Collect OOF arrays + per-fold artifacts inline inside genuine execute_grouped_training_folds
        oof_probs = np.full(ctx.row_count, np.nan, dtype=np.float64)
        oof_preds = np.full(ctx.row_count, -1, dtype=np.int64)
        seen_mask = np.zeros(ctx.row_count, dtype=bool)
        cv_artifacts: list[dict[str, Any]] = []
        cv_fold_mlflow_runs: list[dict[str, Any]] = []
        cv_transformed_feature_names: list[list[str]] = []

        def _capture_fold_artifact(info: dict[str, Any]) -> None:
            fid = int(info["fold_id"])
            ho_idx = np.asarray(info["held_out_indices"], dtype=np.int64)
            pos_p = np.asarray(info["y_prob_positive"], dtype=np.float64)
            preds_c = np.asarray(info["y_pred"], dtype=np.int64)
            if np.any(seen_mask[ho_idx]):
                raise TrainingPipelineError(
                    TrainingErrorCode.OOF_ALIGNMENT_FAILURE,
                    "Duplicate held-out index in Phase 10 fold capture hook.",
                    stage="oof_assembly",
                    safe_context={"fold_id": fid},
                )
            seen_mask[ho_idx] = True
            oof_probs[ho_idx] = pos_p
            oof_preds[ho_idx] = preds_c
            cv_transformed_feature_names.append(list(info["transformed_feature_names"]))

            fold_ev = evaluate_binary_predictions(
                y_true=y_all[ho_idx],
                y_pred=preds_c,
                y_prob_positive=pos_p,
                decision_threshold=APPROVED_DECISION_THRESHOLD,
                derive_predictions_from_probabilities=False,
                evaluation_scope="development_cv_fold",
                fold_index=fid,
                split_fingerprint=splits.split_fingerprint,
            )

            # Start MLflow CV fold run
            fc, frun_id = start_local_run(
                tracking_uri=tracking_uri,
                experiment_id=exp_id,
                run_name=f"{model_type}__cv_fold_{fid}",
                tags={
                    "mlflow.parentRunId": model_group_run_id,
                    "ckd.run_role": "CV_REPRODUCTION_FOLD",
                    "ckd.execution_purpose": EXECUTION_PURPOSE_CV_REPRODUCTION,
                    "ckd.model_type": model_type,
                    "ckd.fold_id": str(fid),
                    "ckd.reservation_id": str(info["reservation_id"]),
                    "ckd.authorization_reference": PHASE10_AUTHORIZATION_REFERENCE,
                    "ckd.dataset_fingerprint": ctx.canonical_dataset_fingerprint,
                    "ckd.split_fingerprint": splits.split_fingerprint,
                    "ckd.production_lineage_eligible": "false",
                },
                params={
                    "model_type": model_type,
                    "execution_purpose": EXECUTION_PURPOSE_CV_REPRODUCTION,
                    "fold_id": fid,
                    "train_rows": info["train_row_count"],
                    "held_out_rows": info["held_out_row_count"],
                    "train_patients": info["train_patient_count"],
                    "held_out_patients": info["held_out_patient_count"],
                    "transformed_feature_count": info["preprocessing_diagnostic"]["post_variance_feature_count"],
                    "requested_config_fingerprint": info["requested_config_fingerprint"],
                    "fold_resolved_fingerprint": info["fold_resolved_fingerprint"],
                    "effective_config_sha256": info["effective_config_sha256"],
                    "reservation_id": info["reservation_id"],
                },
            )

            art_id = f"art_{model_type}_cv_fold{fid}"
            art_out = serialize_stage_verify_and_publish_artifact(
                fitted_pipeline=info["pipeline"],
                artifact_id=art_id,
                run_id=PHASE10_RUN_ID,
                experiment_id=spec["experiment_id"],
                campaign_id=PHASE10_CAMPAIGN_ID,
                trial_id=spec["trial_id"],
                model_type=model_type,
                execution_purpose=EXECUTION_PURPOSE_CV_REPRODUCTION,
                fold_id=fid,
                mlflow_run_id=frun_id,
                dataset_canonical_fingerprint=ctx.canonical_dataset_fingerprint,
                raw_dataset_sha256=ctx.raw_source_sha256,
                split_fingerprint=splits.split_fingerprint,
                feature_schema_identity=feature_schema_id,
                target_schema_identity=target_schema_id,
                requested_config_fingerprint=info["requested_config_fingerprint"],
                effective_config_sha256=info["effective_config_sha256"],
                fold_resolved_fingerprint=info["fold_resolved_fingerprint"],
                training_row_count=info["train_row_count"],
                training_patient_count=info["train_patient_count"],
                transformed_feature_count=info["preprocessing_diagnostic"]["post_variance_feature_count"],
                removed_constant_features=info["removed_constant_features"],
                reservation_id=info["reservation_id"],
                authorization_reference=PHASE10_AUTHORIZATION_REFERENCE,
                reference_X=info["X_held_out"],
                reference_pos_probs=pos_p,
                reference_preds=preds_c,
                metrics_payload=fold_ev.to_sanitized_dict(),
                artifacts_root=artifacts_root,
            )
            cv_artifacts.append(art_out)

            fc.set_tag(frun_id, "ckd.artifact_id", art_id)
            fc.set_tag(frun_id, "ckd.artifact_sha256", art_out["artifact_sha256"])
            finish_local_run(
                fc,
                frun_id,
                status="FINISHED",
                metrics={
                    **dict(fold_ev.metrics),
                    "ece": float(fold_ev.calibration_summary["expected_calibration_error"]),
                    "mce": float(fold_ev.calibration_summary["maximum_calibration_error"]),
                    "artifact_size_bytes": float(art_out["artifact_size_bytes"]),
                    "reload_max_abs_prob_diff": float(art_out["reload_verification"]["max_abs_probability_diff"]),
                },
                metric_prefix="fold.",
                undefined_reasons=dict(fold_ev.undefined_metric_reasons),
                json_artifacts={
                    "manifest.json": art_out["manifest"],
                    "metrics.json": fold_ev.to_sanitized_dict(),
                },
            )
            cv_fold_mlflow_runs.append({"fold_id": fid, "run_id": frun_id, "artifact_id": art_id})
            expected_mlflow_runs.append(
                {
                    "run_id": frun_id,
                    "expected_parent_run_id": model_group_run_id,
                    "expected_reservation_id": str(info["reservation_id"]),
                    "expected_artifact_sha256": art_out["artifact_sha256"],
                    "expected_status": "FINISHED",
                }
            )

        # 1. Execute 5-fold genuine CV reproduction
        req = ResearchTrainingRequest(
            campaign_id=PHASE10_CAMPAIGN_ID,
            trial_id=spec["trial_id"],
            model_type=model_type,
            hyperparameters=dict(spec["hyperparameters"]),
            weighting_policy=spec["weighting_policy"],
            dataset_fingerprint=ctx.canonical_dataset_fingerprint,
            execution_scope=ACTUAL_DEV_EXECUTION_SCOPE,
        )
        cv_result = run_research_training(
            req,
            exec_ctx,
            dataset_context=ctx,
            run_label="principal",
            _phase10_fold_artifact_hook=_capture_fold_artifact,
        )
        if not bool(np.all(seen_mask)) or not bool(np.all(np.isfinite(oof_probs))) or bool(np.any(oof_preds < 0)):
            raise TrainingPipelineError(
                TrainingErrorCode.OOF_ALIGNMENT_FAILURE,
                "Phase 10 captured OOF arrays failed bijection check.",
                stage="oof_assembly",
            )
        cv_result_dict = cv_result.to_sanitized_dict()

        # 2. M8-64 full-precision comparison against M1-A20
        m8_64_report = _evaluate_m8_64_comparison(model_type=model_type, spec=spec, result_dict=cv_result_dict)
        if m8_64_report["material_mismatch"]:
            finish_local_run(
                model_group_client,
                model_group_run_id,
                status="FAILED",
                json_artifacts={"m8_64_mismatch.json": m8_64_report},
            )
            raise TrainingPipelineError(
                TrainingErrorCode.METRIC_VALIDATION_FAILURE,
                "Material M8-64 reproduction mismatch halted model family before full-development refit.",
                stage="oof_aggregation",
            )

        # 3. Landmark {0, 6, 12} & 10-bin calibration diagnostics from reproduced OOF (zero extra fitting)
        landmark_diag = compute_landmark_diagnostics(
            y_true=y_all,
            y_prob_positive=oof_probs,
            y_pred=oof_preds,
            prediction_months=prediction_months,
            split_fingerprint=splits.split_fingerprint,
        )
        reliability_diag = compute_reliability_bins(y_all, oof_probs, num_bins=10)
        cal_ece = float(cv_result_dict["pooled_oof_evaluation"]["calibration_summary"]["expected_calibration_error"])
        cal_mce = float(cv_result_dict["pooled_oof_evaluation"]["calibration_summary"]["maximum_calibration_error"])
        if not (
            math.isclose(reliability_diag["reconstructed_ece"], cal_ece, abs_tol=1e-12)
            and math.isclose(reliability_diag["reconstructed_mce"], cal_mce, abs_tol=1e-12)
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.METRIC_VALIDATION_FAILURE,
                "Primary-model reliability-bin ECE/MCE disagreed with pooled calibration_summary.",
                stage="oof_aggregation",
            )

        # 4. Execute exactly 1 FULL_DEVELOPMENT_REFIT (all 21,000 rows, ZERO held-out prediction record!)
        vcfg = validate_model_configuration(
            model_type,
            dict(spec["hyperparameters"]),
            weighting_policy=spec["weighting_policy"],
            runtime_n_jobs=spec["runtime_n_jobs"],
        )
        scale_choice = vcfg.validated_hyperparameters.get("scale_pos_weight") if model_type == "xgboost" else None
        w_res = resolve_model_weighting(
            model_type,
            policy=vcfg.requested_weighting_policy,
            scale_pos_weight_choice=scale_choice if vcfg.requested_weighting_policy != "training_fold_ratio" else None,
            training_labels=ctx.y,
            partition_role="training",
        )
        validate_active_development_weighting(model_type, w_res)
        validate_preprocessing_input_frame(ctx.X)
        full_bundle = build_model_pipeline(
            model_type,
            dict(vcfg.requested_hyperparameters),
            weighting_policy=vcfg.requested_weighting_policy,
            runtime_n_jobs=vcfg.runtime_n_jobs,
        )
        assert_estimator_unfitted(full_bundle.pipeline)
        full_fold_fp = compute_independent_fold_resolved_fingerprint(vcfg, w_res)
        full_eff_diag = verify_effective_pipeline_configuration(
            full_bundle,
            expected_config_fingerprint=vcfg.config_fingerprint,
            expected_fold_resolved_fingerprint=full_fold_fp,
            require_active_development_domain=True,
        )
        full_eff_sha = str(full_eff_diag["effective_config_sha256"])

        full_exec_id = f"{PHASE10_CAMPAIGN_ID}__{spec['trial_id']}__full_dev_refit"
        full_res_id = f"{full_exec_id}__all_dev__{os.getpid()}"
        reserve_fit_in_ledger(
            ledger_path,
            reservation_id=full_res_id,
            execution_id=full_exec_id,
            model_type=model_type,
            fold_id=0,
            caller_execution_limit=1,
        )
        full_t0 = time.perf_counter()
        with predictive_fit_observer(max_permitted_predictive_fits=1) as full_obs:
            try:
                full_bundle.pipeline.fit(ctx.X, ctx.y)
            except Exception:
                finalize_ledger_reservation(ledger_path, reservation_id=full_res_id, final_status="FAILED")
                raise TrainingPipelineError(
                    TrainingErrorCode.ESTIMATOR_FITTING_FAILURE,
                    "Full-development refit failed.",
                    stage="estimator_fit",
                    safe_context={"model_type": model_type},
                ) from None
        full_fit_s = round(time.perf_counter() - full_t0, 6)
        finalize_ledger_reservation(ledger_path, reservation_id=full_res_id, final_status="SUCCEEDED")

        # Inspect full-dev preprocessing schema independently (do not assume CV count)
        prep_step = full_bundle.preprocessing
        ct_step = prep_step.named_steps.get("column_transformer")
        cf_step = prep_step.named_steps.get("constant_filter")
        pre_var_names = [str(x) for x in ct_step.get_feature_names_out()] if ct_step is not None else []
        if cf_step is not None and pre_var_names:
            sup = cf_step.get_support()
            full_post_names = [nm for nm, keep in zip(pre_var_names, sup) if keep]
            full_removed = [nm for nm, keep in zip(pre_var_names, sup) if not keep]
        else:
            full_post_names = list(pre_var_names)
            full_removed = []

        # Deterministic bounded inference slice (256 rows) for serialization correspondence ONLY
        ref_X = ctx.X.iloc[:256]
        est_step = full_bundle.estimator
        full_classes = validate_binary_class_labels(getattr(full_bundle.pipeline, "classes_", getattr(est_step, "classes_", None)))
        ref_proba = full_bundle.pipeline.predict_proba(ref_X)
        ref_pos = extract_positive_class_probabilities(
            ref_proba,
            classes=full_classes,
            expected_sample_count=len(ref_X),
            row_sum_tolerance=DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
        )
        ref_preds = derive_binary_predictions_from_probabilities(ref_pos, decision_threshold=APPROVED_DECISION_THRESHOLD)

        # MLflow full-development run (NO held-out metrics!)
        full_client, full_mlflow_run_id = start_local_run(
            tracking_uri=tracking_uri,
            experiment_id=exp_id,
            run_name=f"{model_type}__full_dev_refit",
            tags={
                "mlflow.parentRunId": model_group_run_id,
                "ckd.run_role": "FULL_DEVELOPMENT_REFIT",
                "ckd.execution_purpose": EXECUTION_PURPOSE_FULL_DEV_REFIT,
                "ckd.artifact_status": FULL_DEV_ARTIFACT_STATUS,
                "ckd.model_type": model_type,
                "ckd.fold_status": "NOT_APPLICABLE_FULL_DEVELOPMENT_REFIT",
                "ckd.reservation_id": full_res_id,
                "ckd.authorization_reference": PHASE10_AUTHORIZATION_REFERENCE,
                "ckd.dataset_fingerprint": ctx.canonical_dataset_fingerprint,
                "ckd.config_level_cv_split_ref": EXPECTED_PHASE10_SPLIT_FINGERPRINT,
                "ckd.production_lineage_eligible": "false",
            },
            params={
                "model_type": model_type,
                "execution_purpose": EXECUTION_PURPOSE_FULL_DEV_REFIT,
                "training_rows": ctx.row_count,
                "training_patients": ctx.patient_count,
                "transformed_feature_count": len(full_post_names),
                "requested_config_fingerprint": vcfg.config_fingerprint,
                "effective_config_sha256": full_eff_sha,
                "fold_resolved_fingerprint": full_fold_fp,
                "reservation_id": full_res_id,
                "cv_ref_label": FULL_DEV_CV_REF_LABEL,
            },
        )
        full_art_id = f"art_{model_type}_full_dev"
        full_art_out = serialize_stage_verify_and_publish_artifact(
            fitted_pipeline=full_bundle.pipeline,
            artifact_id=full_art_id,
            run_id=PHASE10_RUN_ID,
            experiment_id=spec["experiment_id"],
            campaign_id=PHASE10_CAMPAIGN_ID,
            trial_id=spec["trial_id"],
            model_type=model_type,
            execution_purpose=EXECUTION_PURPOSE_FULL_DEV_REFIT,
            fold_id=None,
            mlflow_run_id=full_mlflow_run_id,
            dataset_canonical_fingerprint=ctx.canonical_dataset_fingerprint,
            raw_dataset_sha256=ctx.raw_source_sha256,
            split_fingerprint=None,
            feature_schema_identity=feature_schema_id,
            target_schema_identity=target_schema_id,
            requested_config_fingerprint=vcfg.config_fingerprint,
            effective_config_sha256=full_eff_sha,
            fold_resolved_fingerprint=full_fold_fp,
            training_row_count=ctx.row_count,
            training_patient_count=ctx.patient_count,
            transformed_feature_count=len(full_post_names),
            removed_constant_features=full_removed,
            reservation_id=full_res_id,
            authorization_reference=PHASE10_AUTHORIZATION_REFERENCE,
            reference_X=ref_X,
            reference_pos_probs=ref_pos,
            reference_preds=ref_preds,
            metrics_payload=None,
            artifacts_root=artifacts_root,
        )
        full_client.set_tag(full_mlflow_run_id, "ckd.artifact_id", full_art_id)
        full_client.set_tag(full_mlflow_run_id, "ckd.artifact_sha256", full_art_out["artifact_sha256"])
        finish_local_run(
            full_client,
            full_mlflow_run_id,
            status="FINISHED",
            metrics={
                "training_duration_seconds": full_fit_s,
                "artifact_size_bytes": float(full_art_out["artifact_size_bytes"]),
                "reload_max_abs_prob_diff": float(full_art_out["reload_verification"]["max_abs_probability_diff"]),
                "training_row_count": float(ctx.row_count),
                "training_patient_count": float(ctx.patient_count),
                "transformed_feature_count": float(len(full_post_names)),
            },
            metric_prefix="full_dev.",
            json_artifacts={"manifest.json": full_art_out["manifest"]},
        )
        expected_mlflow_runs.append(
            {
                "run_id": full_mlflow_run_id,
                "expected_parent_run_id": model_group_run_id,
                "expected_reservation_id": full_res_id,
                "expected_artifact_sha256": full_art_out["artifact_sha256"],
                "expected_status": "FINISHED",
            }
        )

        # Write experiment-level metrics.json, provenance.json, artifact_index.json
        exp_dir = artifacts_root / PHASE10_RUN_ID / spec["experiment_id"]
        exp_dir.mkdir(parents=True, exist_ok=True)
        model_index = {
            "model_type": model_type,
            "run_id": PHASE10_RUN_ID,
            "experiment_id": spec["experiment_id"],
            "mlflow_model_group_run_id": model_group_run_id,
            "artifact_count": len(cv_artifacts) + 1,
            "artifacts": {
                a["artifact_id"]: {
                    "artifact_role": a["artifact_role"],
                    "execution_purpose": a["execution_purpose"],
                    "fold_id": a["fold_id"],
                    "artifact_relative_uri": a["artifact_relative_uri"],
                    "manifest_relative_uri": a["manifest_relative_uri"],
                    "artifact_size_bytes": a["artifact_size_bytes"],
                    "artifact_sha256": a["artifact_sha256"],
                    "manifest_sha256": a["manifest_sha256"],
                    "reservation_id": a["manifest"]["reservation_id"],
                    "mlflow_run_id": a["manifest"]["mlflow_run_id"],
                    "verification_status": a["manifest"]["verification_status"],
                }
                for a in (*cv_artifacts, full_art_out)
            },
        }
        (exp_dir / "artifact_index.json").write_text(json.dumps(model_index, indent=2) + "\n", encoding="utf-8")
        (exp_dir / "metrics.json").write_text(
            json.dumps(
                {
                    "grouped_cv_aggregation": cv_result_dict["grouped_cv_aggregation"],
                    "pooled_oof_evaluation": cv_result_dict["pooled_oof_evaluation"],
                    "m8_64_assessment": m8_64_report,
                    "landmark_diagnostics": landmark_diag,
                    "reliability_bins": reliability_diag,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (exp_dir / "provenance.json").write_text(
            json.dumps(
                {
                    "model_type": model_type,
                    "campaign_id": PHASE10_CAMPAIGN_ID,
                    "trial_id": spec["trial_id"],
                    "run_id": PHASE10_RUN_ID,
                    "experiment_id": spec["experiment_id"],
                    "dataset_canonical_fingerprint": ctx.canonical_dataset_fingerprint,
                    "raw_dataset_sha256": ctx.raw_source_sha256,
                    "split_fingerprint": splits.split_fingerprint,
                    "dec14_status": "OPEN",
                    "dec15_status": "OPEN",
                    "production_lineage_eligible": False,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        # Finish model-family grouping run with unambiguously namespaced metrics
        ms = cv_result_dict["grouped_cv_aggregation"]["metric_summaries"]
        oof_m = cv_result_dict["pooled_oof_evaluation"]["metrics"]
        group_metrics: dict[str, Any] = {}
        for k, s in ms.items():
            group_metrics[f"cv_mean.{k}"] = s["mean"]
            group_metrics[f"cv_std.{k}"] = s["std"]
        for k, v in oof_m.items():
            group_metrics[f"oof_pooled.{k}"] = v
        group_metrics["calibration.oof_brier_score"] = oof_m["brier_score"]
        group_metrics["calibration.oof_ece"] = cal_ece
        group_metrics["calibration.oof_mce"] = cal_mce
        for mo in ("0", "6", "12"):
            lm = landmark_diag["by_landmark"][mo]
            group_metrics[f"landmark_m{mo}.auroc"] = lm["metrics"]["auroc"]
            group_metrics[f"landmark_m{mo}.average_precision"] = lm["metrics"]["average_precision"]
            group_metrics[f"landmark_m{mo}.brier_score"] = lm["metrics"]["brier_score"]
            group_metrics[f"landmark_m{mo}.ece"] = lm["calibration_summary"]["expected_calibration_error"]
        for k, v in m8_64_report["abs_diffs"].items():
            group_metrics[f"repro_abs_diff.{k}"] = v

        model_group_client.set_tag(model_group_run_id, "ckd.m8_64_disposition", m8_64_report["disposition"])
        model_group_client.set_tag(model_group_run_id, "ckd.full_dev_artifact_id", full_art_id)
        model_group_client.set_tag(model_group_run_id, "ckd.full_dev_artifact_sha256", full_art_out["artifact_sha256"])
        finish_local_run(
            model_group_client,
            model_group_run_id,
            status="FINISHED",
            metrics=group_metrics,
            metric_prefix="",
            json_artifacts={
                "artifact_index.json": model_index,
                "m8_64_assessment.json": m8_64_report,
                "landmark_diagnostics.json": landmark_diag,
                "reliability_bins.json": reliability_diag,
            },
        )
        expected_mlflow_runs.append(
            {
                "run_id": model_group_run_id,
                "expected_parent_run_id": campaign_parent_run_id,
                "expected_status": "FINISHED",
            }
        )

        # Verify MLflow retrieval for all 8 runs of this model family
        retrieval_check = verify_mlflow_runs_retrieval(
            tracking_uri=tracking_uri,
            experiment_id=exp_id,
            expected_runs=expected_mlflow_runs,
        )
        if not retrieval_check["all_verified"]:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Local MLflow retrieval verification failed for Phase 10 model family.",
                stage="result_validation",
            )

        handle.close(reason=f"PHASE10_{model_type.upper()}_COMPLETED")
        post_closure_denied = False
        try:
            load_phase10_authorized_research_dataset(
                research_mode_enabled=True,
                phase10_data_authorized=True,
                authorization_reference=PHASE10_AUTHORIZATION_REFERENCE,
                authorization_handle=handle,
            )
        except DataPipelineError as exc:
            if exc.code == DataErrorCode.DATA_ACCESS_DENIED:
                post_closure_denied = True

        # Owned ledger reservations check
        ledger_after = load_assignment_ledger(
            ledger_path, expected_authorization_reference=PHASE10_AUTHORIZATION_REFERENCE
        )
        cv_exec_id = f"{PHASE10_CAMPAIGN_ID}__{spec['trial_id']}__principal"
        owned_reservations = {
            rid: dict(rinfo)
            for rid, rinfo in ledger_after.reservations.items()
            if rinfo.get("execution_id") in {cv_exec_id, full_exec_id}
        }

        payload = {
            "worker_module": "ml.phase10_worker",
            "model_type": model_type,
            "campaign_id": PHASE10_CAMPAIGN_ID,
            "trial_id": spec["trial_id"],
            "run_id": PHASE10_RUN_ID,
            "experiment_id": spec["experiment_id"],
            "cv_execution_id": cv_exec_id,
            "full_dev_execution_id": full_exec_id,
            "cv_fit_observer_telemetry": cv_result.fit_lifecycle_summary.get("fit_observer_telemetry"),
            "full_dev_fit_observer_telemetry": full_obs.to_dict(),
            "dataset_identity": {
                "path": "data/datasets/train.csv",
                "raw_sha256": ctx.raw_source_sha256,
                "raw_size_bytes": ctx.raw_source_size_bytes,
                "canonical_fingerprint": ctx.canonical_dataset_fingerprint,
                "row_count": ctx.row_count,
                "patient_count": ctx.patient_count,
                "positive_count": int(np.sum(y_all == 1)),
                "negative_count": int(np.sum(y_all == 0)),
                "split_fingerprint": splits.split_fingerprint,
                "feature_schema_identity": feature_schema_id,
                "target_schema_identity": target_schema_id,
                "split_validation": split_diag,
            },
            "worker_handle_lifecycle": {
                "final_state": handle.state,
                "closed_reason": handle.closed_reason,
                "post_closure_handle_denied": post_closure_denied,
                "access_telemetry": access_telem,
            },
            "cv_result": cv_result_dict,
            "cv_transformed_feature_names_count": [len(x) for x in cv_transformed_feature_names],
            "m8_64_assessment": m8_64_report,
            "landmark_diagnostics": landmark_diag,
            "reliability_bins": reliability_diag,
            "full_development_refit": {
                "execution_purpose": EXECUTION_PURPOSE_FULL_DEV_REFIT,
                "artifact_status": FULL_DEV_ARTIFACT_STATUS,
                "cv_reference_label": FULL_DEV_CV_REF_LABEL,
                "training_row_count": ctx.row_count,
                "training_patient_count": ctx.patient_count,
                "transformed_feature_count": len(full_post_names),
                "pre_variance_feature_count": len(pre_var_names),
                "removed_constant_features": full_removed,
                "fit_duration_seconds": full_fit_s,
                "reservation_id": full_res_id,
                "held_out_record_issued": False,
                "requested_config_fingerprint": vcfg.config_fingerprint,
                "fold_resolved_fingerprint": full_fold_fp,
                "effective_config_sha256": full_eff_sha,
                "artifact": full_art_out,
            },
            "cv_artifacts": cv_artifacts,
            "artifact_index": model_index,
            "mlflow": {
                "tracking_uri": tracking_uri,
                "experiment_id": exp_id,
                "experiment_name": DEFAULT_EXPERIMENT_NAME,
                "campaign_parent_run_id": campaign_parent_run_id,
                "model_group_run_id": model_group_run_id,
                "cv_fold_runs": cv_fold_mlflow_runs,
                "full_dev_run_id": full_mlflow_run_id,
                "retrieval_verification": retrieval_check,
            },
            "owned_persisted_reservations": owned_reservations,
        }
        out_path = Path(args.result_json_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return 0
    except TrainingPipelineError as exc:
        if model_group_client is not None and model_group_run_id is not None:
            try:
                model_group_client.set_terminated(model_group_run_id, status="FAILED")
            except Exception:
                pass
        err_path = Path(args.result_json_path)
        err_path.parent.mkdir(parents=True, exist_ok=True)
        err_path.write_text(json.dumps({"status": "FAILED", "error": exc.to_dict()}, indent=2) + "\n", encoding="utf-8")
        return 1
    except Exception as exc:
        if model_group_client is not None and model_group_run_id is not None:
            try:
                model_group_client.set_terminated(model_group_run_id, status="FAILED")
            except Exception:
                pass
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
            handle.close(reason="PHASE10_WORKER_FINALLY_CLEANUP")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Genuine bounded Phase 10 model-family worker (M1-A22).")
    parser.add_argument("--model-type", required=True, choices=list(PRIMARY_MODEL_IDS))
    parser.add_argument("--trial-id", required=True)
    parser.add_argument("--authorization-reference", required=True)
    parser.add_argument("--ledger-path", default=str(DEFAULT_ASSIGNMENT_LEDGER_PATH))
    parser.add_argument("--artifacts-root", default=str(DEFAULT_ARTIFACTS_ROOT))
    parser.add_argument("--mlruns-dir", default=str(DEFAULT_MLRUNS_DIR))
    parser.add_argument("--mlflow-campaign-parent-run-id", required=True)
    parser.add_argument("--max-run-seconds", type=float, default=PHASE10_MAX_RUN_SECONDS)
    parser.add_argument("--result-json-path", required=True)
    return _run_model_family(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
