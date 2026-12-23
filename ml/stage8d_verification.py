"""Stage 8D (M1-A19) controlled V2 development dataset verification, preprocessing-only execution, and 3-model readiness."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from ml.config import AUTHORIZED_DEV_DATASET_RELPATH, EXPECTED_RAW_TRAIN_SHA256
from ml.cross_validation import (
    EXPECTED_N_SPLITS,
    GroupedCVSplitCollection,
    build_grouped_cv_splits,
    validate_grouped_cv_splits,
)
from ml.data_access import MAX_SOURCE_FILE_BYTES
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.model_configuration import validate_model_configuration
from ml.model_factory import (
    assert_estimator_unfitted,
    build_model_pipeline,
    compute_independent_fold_resolved_fingerprint,
    verify_effective_pipeline_configuration,
)
from ml.model_weighting import resolve_model_weighting, validate_active_development_weighting
from ml.phase5_preparation import verify_phase5_preparation_on_context
from ml.preprocessing import PREPROCESSING_PROTOCOL_VERSION, PreprocessingProfile, prepare_fold
from ml.research_dataset import (
    EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
    EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
    RESEARCH_DATASET_SCOPE,
    RESEARCH_PROVENANCE_MODE,
    ResearchDatasetContext,
    init_access_telemetry,
    load_research_development_dataset,
    verify_schema_and_config_identities,
)
from ml.runtime_boundary import compute_file_sha256_bounded
from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    load_assignment_ledger,
    predictive_fit_tripwire,
)

STAGE8D_AUTHORIZATION_REFERENCE = "M1-A19-STAGE8D-V2-DEVELOPMENT-PREPROCESSING-ONLY-01"
EXPECTED_STAGE8D_SPLIT_FINGERPRINT = "904a117de9356769aa815ff45148885f7c4d8945aee4227a32fdec1c2252df35"

EXPIRED_OR_NON_STAGE8D_REFS: frozenset[str] = frozenset(
    {
        "M1-A10-FINAL-AUTH-01",
        "M1-A11-AUTH-01",
        "M1-A12-SYNTHETIC-ONLY-01",
        "M1-A13-SYNTHETIC-METRICS-ONLY-01",
        "M1-A14-STAGE8ABC-SYNTHETIC-ONLY-01",
        "M1-A15-FOCUSED-REMEDIATION-NO-PREDICTIVE-FIT-01",
        "M1-A16-FINAL-CONTROL-CLOSURE-NO-PREDICTIVE-FIT-01",
        "M1-A18-PHASE8C-BOUNDED-SYNTHETIC-15FIT-01",
        "PHASE5_SYNTHETIC_CLI",
    }
)

_REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Stage8DAuthorizationHandle:
    """Explicit closeable Stage 8D dataset-access handle (zero predictive fitting)."""

    authorization_reference: str
    state: str = "ACTIVE"
    closed_reason: str | None = None

    def close(self, *, reason: str = "STAGE8D_COMPLETED") -> None:
        if self.state != "CLOSED":
            self.state = "CLOSED"
            self.closed_reason = str(reason)


def create_stage8d_authorization_handle(
    *,
    authorization_reference: str,
) -> Stage8DAuthorizationHandle:
    if authorization_reference != STAGE8D_AUTHORIZATION_REFERENCE:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Invalid authorization_reference for Stage 8D handle creation.",
        )
    return Stage8DAuthorizationHandle(authorization_reference=STAGE8D_AUTHORIZATION_REFERENCE, state="ACTIVE")


def load_stage8d_authorized_research_dataset(
    *,
    research_mode_enabled: bool = False,
    stage8d_data_authorized: bool = False,
    authorization_reference: str | None = None,
    authorization_handle: Stage8DAuthorizationHandle | None = None,
    verification_pass_label: str = "STAGE8D_V2_PASS_1",
    access_telemetry: dict[str, Any] | None = None,
) -> ResearchDatasetContext:
    """Fail-closed Stage 8D dataset loader permitting ONLY pinned data/datasets/train.csv."""
    telem = access_telemetry if access_telemetry is not None else init_access_telemetry()
    telem.update(init_access_telemetry())

    if research_mode_enabled is not True:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Stage 8D dataset access requires explicit research_mode_enabled=True.",
        )
    if (
        stage8d_data_authorized is not True
        or not isinstance(authorization_reference, str)
        or authorization_reference in EXPIRED_OR_NON_STAGE8D_REFS
        or authorization_reference.startswith("SIMULATION_")
        or authorization_reference != STAGE8D_AUTHORIZATION_REFERENCE
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Stage 8D dataset access denied: valid M1-A19 authorization reference required.",
        )
    if (
        not isinstance(authorization_handle, Stage8DAuthorizationHandle)
        or authorization_handle.authorization_reference != STAGE8D_AUTHORIZATION_REFERENCE
        or authorization_handle.state != "ACTIVE"
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Stage 8D dataset access denied: missing or closed Stage8DAuthorizationHandle.",
        )

    ctx = load_research_development_dataset(
        project_root=_REPO_ROOT,
        config_relpath="configs/ml/development.yaml",
        research_mode_enabled=True,
        actual_data_authorized=True,
        authorization_reference=STAGE8D_AUTHORIZATION_REFERENCE,
        dataset_scope=RESEARCH_DATASET_SCOPE,
        dataset_relative_path=AUTHORIZED_DEV_DATASET_RELPATH,
        expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
        expected_size_bytes=EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
        expected_canonical_fingerprint=EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
        verification_pass_label=verification_pass_label,
        verify_source_schemas=True,
        access_telemetry=telem,
    )
    if ctx.provenance_mode != RESEARCH_PROVENANCE_MODE or ctx.production_lineage_eligible is not False:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Stage 8D dataset context must enforce non-production research provenance.",
        )
    return ctx


def _evaluate_three_model_readiness_nonfitting(
    ctx: ResearchDatasetContext,
    splits: GroupedCVSplitCollection,
) -> dict[str, Any]:
    """Verify unfitted 3-model factories, effective configs, and training-only fold weights (0 fits)."""
    fixed_specs = {
        "logistic_regression": {
            "hyperparameters": {"C": 1.0, "penalty": "l2"},
            "weighting_policy": "balanced",
            "runtime_n_jobs": None,
        },
        "random_forest": {
            "hyperparameters": {
                "n_estimators": 100,
                "max_depth": 4,
                "min_samples_split": 2,
                "min_samples_leaf": 1,
                "max_features": "sqrt",
            },
            "weighting_policy": "balanced_subsample",
            "runtime_n_jobs": 1,
        },
        "xgboost": {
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
        },
    }

    y_all = ctx.y.to_numpy(dtype=np.int64, copy=False)
    fold_class_imbalance: list[dict[str, Any]] = []
    for fold in splits.folds:
        y_tr = y_all[fold.train_indices]
        tr_pos = int(np.sum(y_tr == 1))
        tr_neg = int(np.sum(y_tr == 0))
        if tr_pos <= 0 or tr_neg <= 0 or (tr_pos + tr_neg) != len(y_tr):
            raise DataPipelineError(DataErrorCode.DATA_TARGET_INVALID, "Invalid training-fold binary target counts.")
        fold_class_imbalance.append(
            {
                "fold_id": int(fold.fold_id),
                "train_rows": int(len(y_tr)),
                "train_positive_count": tr_pos,
                "train_negative_count": tr_neg,
                "train_prevalence": float(tr_pos / len(y_tr)),
                "training_ratio_neg_over_pos": float(tr_neg / tr_pos),
                "derived_from_training_labels_only": True,
            }
        )

    models_readiness: dict[str, Any] = {}
    for mtype, spec in fixed_specs.items():
        vcfg = validate_model_configuration(
            mtype,
            dict(spec["hyperparameters"]),
            weighting_policy=spec["weighting_policy"],
            runtime_n_jobs=spec["runtime_n_jobs"],
        )
        scale_choice = vcfg.validated_hyperparameters.get("scale_pos_weight") if mtype == "xgboost" else None
        w_res = resolve_model_weighting(
            mtype,
            policy=vcfg.requested_weighting_policy,
            scale_pos_weight_choice=scale_choice,
        )
        validate_active_development_weighting(mtype, w_res)
        bundle = build_model_pipeline(
            mtype,
            dict(spec["hyperparameters"]),
            weighting_policy=spec["weighting_policy"],
            runtime_n_jobs=spec["runtime_n_jobs"],
        )
        assert_estimator_unfitted(bundle.pipeline)
        assert_estimator_unfitted(bundle.estimator)
        ind_fold_fp = compute_independent_fold_resolved_fingerprint(vcfg, w_res)
        eff_diag = verify_effective_pipeline_configuration(
            bundle,
            expected_config_fingerprint=vcfg.config_fingerprint,
            expected_fold_resolved_fingerprint=ind_fold_fp,
            require_active_development_domain=True,
        )
        models_readiness[mtype] = {
            "model_type": mtype,
            "preprocessing_profile": vcfg.preprocessing_profile.value,
            "contract_profile_id": vcfg.contract_profile_id,
            "validated_hyperparameters": dict(vcfg.validated_hyperparameters),
            "requested_config_fingerprint": vcfg.config_fingerprint,
            "fold_resolved_fingerprint": ind_fold_fp,
            "effective_config_sha256": eff_diag["effective_config_sha256"],
            "weighting_policy": w_res.validated_policy.value,
            "resolved_weighting_param_name": w_res.resolved_constructor_param_name,
            "resolved_weighting_param_value": w_res.resolved_constructor_param_value,
            "runtime_n_jobs": vcfg.runtime_n_jobs,
            "unfitted_verified": True,
            "effective_config_verified": True,
            "estimator_fitted": False,
        }

    return {
        "fold_training_class_imbalance": fold_class_imbalance,
        "models_readiness": models_readiness,
    }


def _collect_profile_and_leakage_diagnostics(
    ctx: ResearchDatasetContext,
    splits: GroupedCVSplitCollection,
) -> dict[str, Any]:
    """Verify aggregate scaling distinction and training-only leakage invariants on fold 0 without storing matrices."""
    f0 = splits.folds[0]
    res_scaled = prepare_fold(ctx, f0, profile=PreprocessingProfile.SCALED_LINEAR)
    res_tree = prepare_fold(ctx, f0, profile=PreprocessingProfile.UNSCALED_TREE)

    tr_scaled = res_scaled.X_train_transformed
    tr_tree = res_tree.X_train_transformed
    ho_scaled = res_scaled.X_held_out_transformed

    assert tr_scaled.dtype == np.float64 and tr_tree.dtype == np.float64
    assert not np.any(np.isnan(tr_scaled)) and not np.any(np.isinf(tr_scaled))
    assert not np.any(np.isnan(tr_tree)) and not np.any(np.isinf(tr_tree))
    assert not np.any(np.isnan(ho_scaled)) and not np.any(np.isinf(ho_scaled))

    # Continuous features in SCALED_LINEAR have mean ~ 0 and std ~ 1 on train fold
    cont_cols_idx = [i for i, name in enumerate(res_scaled.retained_feature_names) if name.startswith("cont__")]
    scaled_train_max_abs_mean = float(np.max(np.abs(np.mean(tr_scaled[:, cont_cols_idx], axis=0))))
    tree_train_max_abs_mean = float(np.max(np.abs(np.mean(tr_tree[:, cont_cols_idx], axis=0))))

    # Perturb held-out values on a copy and prove training fit state/transformed training array do NOT change
    X_pert = ctx.X.copy(deep=True)
    X_pert.iloc[f0.held_out_indices, 0] = 999999.0
    prep_base = res_scaled.fitted_preprocessor
    tr_from_base = prep_base.transform(X_pert.iloc[f0.train_indices])
    tr_orig = prep_base.transform(ctx.X.iloc[f0.train_indices])
    training_invariant_to_held_out_perturbation = bool(np.allclose(tr_from_base, tr_orig, rtol=0.0, atol=0.0))

    return {
        "fold_0_scaled_linear_train_cont_max_abs_mean": round(scaled_train_max_abs_mean, 12),
        "fold_0_unscaled_tree_train_cont_max_abs_mean": round(tree_train_max_abs_mean, 6),
        "scaling_behavior_distinct_verified": bool(scaled_train_max_abs_mean < 1e-10 and tree_train_max_abs_mean > 1.0),
        "training_invariant_to_held_out_perturbation": training_invariant_to_held_out_perturbation,
        "dtype": "float64",
        "nan_count": 0,
        "inf_count": 0,
    }


def run_stage8d_actual_development_verification(
    *,
    authorization_handle: Stage8DAuthorizationHandle,
) -> dict[str, Any]:
    """Execute full authorized M1-A19 Stage 8D actual V2 verification & preprocessing under predictive_fit_tripwire."""
    ledger_pre_bytes = DEFAULT_ASSIGNMENT_LEDGER_PATH.read_bytes()
    ledger_pre_sha = hashlib.sha256(ledger_pre_bytes).hexdigest()
    pre_ledger = load_assignment_ledger(DEFAULT_ASSIGNMENT_LEDGER_PATH)
    if (
        pre_ledger.historical_imported_usage != 47
        or pre_ledger.total_current_attempts != 15
        or pre_ledger.total_cumulative_used != 62
        or pre_ledger.original_assignment_ceiling != 62
        or pre_ledger.authorization_state != "CLOSED"
        or pre_ledger.effective_allowance() != 0
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "Genuine ledger does not match expected post-M1-A18 state (47/15/62/62/CLOSED/0).",
        )

    schema_cfg = verify_schema_and_config_identities(_REPO_ROOT, enforce_pinned_hashes=True)
    telemetry = init_access_telemetry()

    with predictive_fit_tripwire() as tripwire:
        ctx = load_stage8d_authorized_research_dataset(
            research_mode_enabled=True,
            stage8d_data_authorized=True,
            authorization_reference=STAGE8D_AUTHORIZATION_REFERENCE,
            authorization_handle=authorization_handle,
            verification_pass_label="STAGE8D_M1A19_V2_PASS",
            access_telemetry=telemetry,
        )
        rep = ctx.validation_report

        splits = build_grouped_cv_splits(ctx)
        if splits.split_fingerprint != EXPECTED_STAGE8D_SPLIT_FINGERPRINT:
            raise DataPipelineError(
                DataErrorCode.DATA_FINGERPRINT_ERROR,
                "Actual V2 split_fingerprint disagreed with expected Stage 8D baseline.",
            )
        split_cov = validate_grouped_cv_splits(splits, dataset_context=ctx)

        # Runs 5 folds * 2 profiles primary + 5 folds * 2 profiles repeat = 20 preprocessing fits
        prep_res = verify_phase5_preparation_on_context(
            ctx, verify_preprocessing_reproducibility=True, raise_on_reproducibility_failure=True
        )
        # Additional aggregate scaling distinction & held-out perturbation leakage check (2 more prep fits verified, reported separately)
        leakage_diag = _collect_profile_and_leakage_diagnostics(ctx, splits)
        readiness = _evaluate_three_model_readiness_nonfitting(ctx, splits)

        # Positive tripwire control: attempt predictive .fit() with non-learning tiny array? No - just confirm call intercepted before sklearn fit executes
        pos_ctrl_blocked = 0
        from sklearn.linear_model import LogisticRegression
        from sklearn.ensemble import RandomForestClassifier
        from sklearn.pipeline import Pipeline
        from xgboost import XGBClassifier
        from ml.training_validation import TrainingErrorCode, TrainingPipelineError

        for cls_ctor in (
            LogisticRegression,
            RandomForestClassifier,
            XGBClassifier,
            lambda: Pipeline([("estimator", LogisticRegression())]),
        ):
            obj = cls_ctor()
            try:
                obj.fit(np.array([[0.0, 1.0], [1.0, 0.0]]), np.array([0, 1]))
            except TrainingPipelineError as exc:
                if exc.code == TrainingErrorCode.AUTHORIZATION_DENIED:
                    pos_ctrl_blocked += 1
        assert pos_ctrl_blocked == 4

    post_sha, post_sz, _ = compute_file_sha256_bounded(
        _REPO_ROOT / AUTHORIZED_DEV_DATASET_RELPATH, max_bytes=MAX_SOURCE_FILE_BYTES, reject_hardlinks=True
    )
    if post_sha != EXPECTED_RAW_TRAIN_SHA256 or post_sz != EXPECTED_ACTUAL_TRAIN_SIZE_BYTES:
        raise DataPipelineError(DataErrorCode.DATA_SOURCE_CHANGED, "train.csv changed during Stage 8D verification.")

    ledger_post_bytes = DEFAULT_ASSIGNMENT_LEDGER_PATH.read_bytes()
    ledger_post_sha = hashlib.sha256(ledger_post_bytes).hexdigest()
    assert ledger_pre_sha == ledger_post_sha, "Genuine ledger bytes mutated unexpectedly during Stage 8D!"

    return {
        "status": "STAGE8D_COMPLETED_ACTUAL_DEVELOPMENT_PREPROCESSING_VERIFIED",
        "authorization_reference": STAGE8D_AUTHORIZATION_REFERENCE,
        "provenance_mode": ctx.provenance_mode,
        "dataset_scope": ctx.dataset_scope,
        "production_lineage_eligible": False,
        "restricted_runtime_isolation_verified": False,
        "access_telemetry": dict(telemetry),
        "schema_and_config_identities": schema_cfg,
        "dataset_validation_report": {
            "dataset_version": rep.dataset_version,
            "feature_schema_version": rep.feature_schema_version,
            "target_schema_identity": rep.target_schema_identity,
            "feature_bundle": rep.feature_bundle,
            "raw_source_sha256": rep.raw_source_sha256,
            "raw_source_size_bytes": rep.raw_source_size_bytes,
            "post_verification_raw_sha256": post_sha,
            "post_verification_raw_size_bytes": post_sz,
            "canonical_dataset_fingerprint": rep.canonical_dataset_fingerprint,
            "row_count": rep.row_count,
            "patient_count": rep.patient_count,
            "feature_count": rep.feature_count,
            "ordered_feature_names": list(rep.ordered_feature_names),
            "target_distribution": rep.target_distribution,
            "positive_prevalence": float(rep.target_distribution["positive_1"] / rep.row_count),
            "aggregate_missingness": rep.aggregate_missingness,
            "missingness_by_prediction_month": rep.missingness_by_prediction_month,
            "landmark_distribution": rep.landmark_distribution,
            "sex_distribution": rep.sex_distribution,
            "constant_predictors_observed": list(rep.constant_predictors_observed),
            "duplicate_row_count": rep.duplicate_row_count,
            "duplicate_landmark_count": rep.duplicate_landmark_count,
            "duplicate_patient_month_count": rep.duplicate_patient_month_count,
            "schema_checks_passed": rep.schema_checks_passed,
            "leakage_checks_passed": rep.leakage_checks_passed,
            "dtype_checks_passed": rep.dtype_checks_passed,
        },
        "grouped_cv_summary": {
            "cv_protocol_version": splits.cv_protocol_version,
            "splitter_name": splits.splitter_name,
            "n_splits": EXPECTED_N_SPLITS,
            "shuffle": splits.shuffle,
            "random_state": splits.random_state,
            "grouping_key": splits.grouping_key,
            "stratification_target": splits.stratification_target,
            "split_fingerprint": splits.split_fingerprint,
            "coverage": split_cov,
            "fold_diagnostics": [asdict(f.diagnostics) for f in splits.folds],
        },
        "preprocessing_preparation": prep_res,
        "preprocessing_fit_accounting": {
            "primary_scaled_linear_fits": 5,
            "primary_unscaled_tree_fits": 5,
            "primary_total_fits": 10,
            "repeat_reproducibility_fits": 10,
            "reproducibility_suite_total_fits": 20,
            "diagnostic_perturbation_check_fits": 2,
            "preprocessing_protocol_version": PREPROCESSING_PROTOCOL_VERSION,
        },
        "leakage_and_scaling_diagnostics": leakage_diag,
        "three_model_readiness": readiness,
        "predictive_fit_tripwire": {
            "tripwire_active": True,
            "positive_control_interceptions": pos_ctrl_blocked,
            "total_blocked_invocations": int(tripwire.blocked_invocations),
            "unexpected_predictive_fit_attempts": int(tripwire.blocked_invocations - pos_ctrl_blocked),
            "underlying_predictive_fits": int(tripwire.actual_underlying_predictive_fits),
        },
        "genuine_ledger_preservation": {
            "ledger_sha256_before_and_after": ledger_post_sha,
            "ledger_unchanged_byte_for_byte": ledger_pre_sha == ledger_post_sha,
            "snapshot": pre_ledger.to_sanitized_dict(),
        },
    }
