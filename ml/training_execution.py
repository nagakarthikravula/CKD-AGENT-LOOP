"""Per-fold trusted execution, pre-fit verification gate, and execution-owned record issuance (P8-A15-05/06, P8-A17-01/02)."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from ml.cross_validation import EXPECTED_N_SPLITS, GroupedCVSplitCollection
from ml.metric_aggregation import assemble_and_evaluate_trusted_oof_from_records
from ml.metric_validation import (
    APPROVED_DECISION_THRESHOLD,
    DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
    MetricErrorCode,
    MetricValidationError,
    derive_binary_predictions_from_probabilities,
    extract_positive_class_probabilities,
    validate_binary_class_labels,
    validate_binary_predicted_labels,
)
from ml.metrics import METRIC_DEFINITION_PROTOCOL_VERSION
from ml.model_configuration import ModelConfigurationError, ValidatedModelConfiguration
from ml.model_factory import (
    ModelPipelineBundle,
    assert_estimator_unfitted,
    build_model_pipeline,
    compute_independent_fold_resolved_fingerprint,
    verify_effective_pipeline_configuration,
)
from ml.model_weighting import ModelWeightingResolution, validate_active_development_weighting
from ml.preprocessing import validate_preprocessing_input_frame
from ml.research_dataset import ResearchDatasetContext
from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    GENUINE_LEDGER_SCOPE,
    AssignmentFitLedgerSnapshot,
    finalize_ledger_reservation,
    load_assignment_ledger,
    reserve_fit_in_ledger,
    resolve_authorization_fit_allowance,
)
from ml.training_results import (
    TRUSTED_FOLD_RECORD_PROVENANCE,
    ExpectedFoldIdentity,
    FoldExecutionRecord,
    ResearchTrainingResult,
    TrustedFoldPredictionRecord,
    _canonical_fold_record_payload_and_digest,
)
from ml.training_validation import (
    APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
    FitBudgetTracker,
    ResearchTrainingExecutionContext,
    ResearchTrainingRequest,
    TrainingErrorCode,
    TrainingPipelineError,
    validate_training_authorization,
)

# Execution-owned HMAC signing secret (P8-A17-01): NEVER exported and NEVER used by any standalone signer callable.
_EXECUTION_OWNED_GENUINE_HMAC_KEY: bytes = os.urandom(32)
_ACTIVE_CONTROLLED_FOLD_STATES: dict[int, "_ControlledFoldExecutionState"] = {}


def _verify_genuine_record_hmac_tag(encoded: bytes, tag: str) -> bool:
    """Verify-only predicate bound directly by TrustedFoldPredictionRecord.verify_integrity."""
    if not isinstance(encoded, (bytes, bytearray)) or not isinstance(tag, str) or len(tag) != 64:
        return False
    expected = hmac.new(_EXECUTION_OWNED_GENUINE_HMAC_KEY, bytes(encoded), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, tag)


def _compute_values_binding_digest(
    ordered_indices: tuple[int, ...],
    ordered_probs: tuple[float, ...],
    ordered_preds: tuple[int, ...],
) -> str:
    payload = {
        "ordered_held_out_indices": list(ordered_indices),
        "ordered_y_prob_positive": [float(x) for x in ordered_probs],
        "ordered_y_pred": [int(x) for x in ordered_preds],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


@dataclass
class _ControlledFoldExecutionState:
    """Single-use internal execution state owned strictly by execute_grouped_training_folds (P8-A17-02)."""

    execution_id: str
    model_type: str
    fold_id: int
    reservation_id: str
    authorization_reference: str
    dataset_canonical_fingerprint: str
    split_fingerprint: str
    requested_config_fingerprint: str
    fold_resolved_fingerprint: str
    effective_config_sha256: str
    ledger_target: Path
    pipeline_obj_id: int
    estimator_obj_id: int
    state_nonce: bytes = field(default_factory=lambda: os.urandom(32))
    reserved: bool = False
    fit_completed: bool = False
    finalized: bool = False
    prediction_completed: bool = False
    prediction_op_id: str = ""
    values_binding_sha256: str = ""
    consumed: bool = False
    revoked: bool = False

    def revoke(self) -> None:
        self.revoked = True
        self.consumed = True
        _ACTIVE_CONTROLLED_FOLD_STATES.pop(id(self), None)


def _verify_execution_owned_issuance_authority(
    *,
    fold_state: _ControlledFoldExecutionState,
    execution_id: str,
    model_type: str,
    fold_id: int,
    reservation_id: str,
    finalized_ledger_snapshot: Any,
    pipeline: Any,
    estimator: Any,
    dataset_canonical_fingerprint: str,
    split_fingerprint: str,
    requested_config_fingerprint: str,
    fold_resolved_fingerprint: str,
    effective_config_sha256: str,
    ordered_indices: tuple[int, ...],
    ordered_probs: tuple[float, ...],
    ordered_preds: tuple[int, ...],
) -> str:
    """Verify live controlled-execution provenance and atomically consume authority, returning bound capability digest."""
    from sklearn.exceptions import NotFittedError
    from sklearn.utils.validation import check_is_fitted

    if (
        not isinstance(fold_state, _ControlledFoldExecutionState)
        or id(fold_state) not in _ACTIVE_CONTROLLED_FOLD_STATES
        or fold_state.revoked
        or fold_state.consumed
    ):
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            "Controlled execution authority is missing, revoked, or already consumed.",
            safe_context={"fold_id": fold_id},
        )
    if (
        fold_state.execution_id != execution_id
        or fold_state.model_type != model_type
        or fold_state.fold_id != int(fold_id)
        or fold_state.reservation_id != reservation_id
        or fold_state.pipeline_obj_id != id(pipeline)
        or fold_state.estimator_obj_id != id(estimator)
        or not fold_state.reserved
        or not fold_state.fit_completed
        or not fold_state.finalized
        or not fold_state.prediction_completed
        or not fold_state.prediction_op_id
    ):
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            "Controlled execution state does not match active fit and prediction sequence.",
            safe_context={"fold_id": fold_id},
        )
    if (
        fold_state.dataset_canonical_fingerprint != dataset_canonical_fingerprint
        or fold_state.split_fingerprint != split_fingerprint
        or fold_state.requested_config_fingerprint != requested_config_fingerprint
        or fold_state.fold_resolved_fingerprint != fold_resolved_fingerprint
        or fold_state.effective_config_sha256 != effective_config_sha256
    ):
        raise MetricValidationError(
            MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
            "Controlled execution dataset/split/configuration identities disagree with original context.",
            safe_context={"fold_id": fold_id},
        )
    observed_values_sha = _compute_values_binding_digest(ordered_indices, ordered_probs, ordered_preds)
    if not fold_state.values_binding_sha256 or not hmac.compare_digest(
        fold_state.values_binding_sha256, observed_values_sha
    ):
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            "Controlled execution prediction values disagree with original predicted output.",
            safe_context={"fold_id": fold_id},
        )
    if not isinstance(finalized_ledger_snapshot, AssignmentFitLedgerSnapshot):
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            "Genuine issuance requires finalized genuine AssignmentFitLedgerSnapshot.",
            safe_context={"fold_id": fold_id},
        )
    persisted_snap = load_assignment_ledger(
        fold_state.ledger_target,
        expected_authorization_reference=fold_state.authorization_reference,
    )
    for snap_check in (finalized_ledger_snapshot, persisted_snap):
        if (
            snap_check.ledger_scope != GENUINE_LEDGER_SCOPE
            or snap_check.authorization_reference != fold_state.authorization_reference
            or snap_check.authorization_reference.startswith("SIMULATION_")
            or snap_check.current_authorization_allowance < 1
            or resolve_authorization_fit_allowance(snap_check.authorization_reference) < 1
        ):
            raise MetricValidationError(
                MetricErrorCode.INVALID_OOF_COVERAGE,
                "Genuine authorization or persisted genuine ledger allowance verification failed.",
                safe_context={"fold_id": fold_id},
            )
        res_entry = snap_check.reservations.get(reservation_id)
        if (
            not isinstance(res_entry, dict)
            or res_entry.get("status") != "SUCCEEDED"
            or res_entry.get("execution_id") != execution_id
            or res_entry.get("model_type") != model_type
            or res_entry.get("fold_id") != int(fold_id)
        ):
            raise MetricValidationError(
                MetricErrorCode.INVALID_OOF_COVERAGE,
                "Persisted genuine SUCCEEDED reservation verification failed.",
                safe_context={"fold_id": fold_id},
            )
    try:
        check_is_fitted(pipeline)
        if not hasattr(pipeline, "classes_"):
            raise NotFittedError("Missing fitted classes_")
    except Exception:
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            "Supplementary fitted-pipeline check failed during genuine issuance.",
            safe_context={"fold_id": fold_id},
        ) from None

    fold_state.consumed = True
    _ACTIVE_CONTROLLED_FOLD_STATES.pop(id(fold_state), None)
    cap_binding = (
        f"{execution_id}|{model_type}|{fold_id}|{reservation_id}|{fold_state.prediction_op_id}|"
        f"{dataset_canonical_fingerprint}|{split_fingerprint}|{requested_config_fingerprint}|"
        f"{fold_resolved_fingerprint}|{effective_config_sha256}|{observed_values_sha}"
    ).encode("utf-8") + fold_state.state_nonce
    return hmac.new(_EXECUTION_OWNED_GENUINE_HMAC_KEY, cap_binding, hashlib.sha256).hexdigest()


def execute_pre_fit_verification_gate(
    *,
    fold_id: int,
    bundle: ModelPipelineBundle,
    validated_config: ValidatedModelConfiguration,
    weighting_resolution: ModelWeightingResolution,
    execution_context: ResearchTrainingExecutionContext,
    reservation_id: str,
    execution_id: str = "genuine_exec",
    allow_nonfitting_orchestration: bool = False,
) -> dict[str, Any]:
    """Ordered pre-fit gate executed immediately before fitting (Section 27 / Section 66).

    Order:
    1. Execution authorization (rejects 0-allowance predictive fitting under M1-A16).
    2. Active weighting domain validation.
    3. Unfitted state check.
    4. Independent requested + fold_resolved + effective live configuration verification.
    5. Synchronized assignment ledger reservation immediately prior to fitting.
    """
    auth_info = validate_training_authorization(
        execution_context,
        allow_nonfitting_orchestration=allow_nonfitting_orchestration,
    )

    try:
        validate_active_development_weighting(bundle.model_type, weighting_resolution)
    except ModelConfigurationError as exc:
        raise TrainingPipelineError(
            TrainingErrorCode.UNSUPPORTED_WEIGHTING_POLICY,
            "Weighting resolution failed active domain check.",
            stage="weighting_validation",
            safe_context={"fold_id": fold_id, "model_type": bundle.model_type, **exc.safe_context},
        ) from None

    try:
        assert_estimator_unfitted(bundle.pipeline)
    except ModelConfigurationError:
        raise TrainingPipelineError(
            TrainingErrorCode.PRE_FITTED_COMPONENT_DETECTED,
            "Pre-fitted component detected before fitting.",
            stage="effective_configuration_verification",
            safe_context={"fold_id": fold_id, "model_type": bundle.model_type},
        ) from None

    expected_fold_fp = compute_independent_fold_resolved_fingerprint(
        validated_config, weighting_resolution
    )
    try:
        eff_diag = verify_effective_pipeline_configuration(
            bundle,
            expected_config_fingerprint=validated_config.config_fingerprint,
            expected_fold_resolved_fingerprint=expected_fold_fp,
            require_active_development_domain=True,
        )
    except ModelConfigurationError as exc:
        raise TrainingPipelineError(
            TrainingErrorCode.EFFECTIVE_CONFIGURATION_MISMATCH,
            "Live pipeline effective configuration failed verification.",
            stage="effective_configuration_verification",
            safe_context={"fold_id": fold_id, "model_type": bundle.model_type, **exc.safe_context},
        ) from None

    ledger_target = (
        execution_context.ledger_path
        if execution_context.ledger_path is not None
        else DEFAULT_ASSIGNMENT_LEDGER_PATH
    )
    reserved_snapshot = None
    if not allow_nonfitting_orchestration:
        reserved_snapshot = reserve_fit_in_ledger(
            ledger_target,
            reservation_id=reservation_id,
            execution_id=execution_id,
            model_type=bundle.model_type,
            fold_id=fold_id,
            caller_execution_limit=execution_context.max_fit_attempts,
        )

    return {
        "gate_passed": True,
        "authorization": auth_info,
        "expected_fold_resolved_fingerprint": expected_fold_fp,
        "effective_verification": eff_diag,
        "reserved_ledger_snapshot": reserved_snapshot,
    }


def execute_grouped_training_folds(
    *,
    request: ResearchTrainingRequest,
    execution_context: ResearchTrainingExecutionContext,
    validated_config: ValidatedModelConfiguration,
    weighting_resolution: ModelWeightingResolution,
    dataset_context: ResearchDatasetContext,
    split_collection: GroupedCVSplitCollection,
    budget_tracker: FitBudgetTracker,
    run_label: str = "principal",
    _internal_bundle_hook: Callable[[int, ModelPipelineBundle], ModelPipelineBundle] | None = None,
    _internal_nonfitting_double_predictor: Callable[[int, Any, np.ndarray], tuple[tuple[int, int], np.ndarray, np.ndarray]] | None = None,
    _internal_fold_artifact_hook: Callable[[dict[str, Any]], None] | None = None,
) -> ResearchTrainingResult:
    """Execute validated 5-fold pipeline with per-fold expected identity mapping and execution-owned records."""
    t0 = time.perf_counter()
    model_type = request.model_type
    X = dataset_context.X
    y = dataset_context.y
    groups = dataset_context.groups
    g_arr = groups.to_numpy(dtype=object, copy=False)
    is_nonfitting_sim = _internal_nonfitting_double_predictor is not None
    execution_id = f"{request.campaign_id}__{request.trial_id}__{run_label}"

    if len(split_collection.folds) != EXPECTED_N_SPLITS:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_GROUPED_SPLIT,
            "Expected 5 grouped folds.",
            stage="split_validation",
        )

    live_pipelines: list[Any] = []
    live_preprocessors: list[Any] = []
    live_estimators: list[Any] = []

    trusted_fold_records: list[TrustedFoldPredictionRecord] = []
    expected_fold_identities: dict[int, ExpectedFoldIdentity] = {}
    fold_execution_meta: list[dict[str, Any]] = []
    reference_effective_sha: str | None = None
    total_pre_fits = 0
    total_est_fits = 0
    fold_preprocessing_diagnostics: list[dict[str, Any]] = []

    for expected_fid, fold in enumerate(split_collection.folds):
        if time.perf_counter() - t0 > float(execution_context.max_run_seconds):
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Wall-clock runtime cap exceeded.",
                stage="fold_metrics",
                safe_context={"fold_id": expected_fid},
            )
        if fold.fold_id != expected_fid:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_GROUPED_SPLIT,
                "Non-canonical fold ordering.",
                stage="split_validation",
                safe_context={"fold_id": expected_fid},
            )

        tr_idx = fold.train_indices
        ho_idx = fold.held_out_indices
        tr_set = set(tr_idx.tolist())
        ho_set = set(ho_idx.tolist())
        row_overlap = len(tr_set & ho_set)
        tr_patients = set(g_arr[tr_idx].tolist())
        ho_patients = set(g_arr[ho_idx].tolist())
        pat_overlap = len(tr_patients & ho_patients)
        if row_overlap != 0 or pat_overlap != 0:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_GROUPED_SPLIT,
                "Overlap detected in fold.",
                stage="split_validation",
                safe_context={"fold_id": expected_fid},
            )

        X_tr = X.iloc[tr_idx]
        y_tr = y.iloc[tr_idx]
        X_ho = X.iloc[ho_idx]

        try:
            validate_preprocessing_input_frame(X_tr)
            validate_preprocessing_input_frame(X_ho)
        except Exception as exc:
            raise TrainingPipelineError(
                TrainingErrorCode.PREPROCESSING_FAILURE,
                f"Preprocessing input validation failed ({type(exc).__name__}).",
                stage="preprocessing_validation",
                safe_context={"fold_id": expected_fid},
            ) from None

        try:
            bundle = build_model_pipeline(
                model_type,
                dict(validated_config.requested_hyperparameters),
                weighting_policy=validated_config.requested_weighting_policy,
                runtime_n_jobs=validated_config.runtime_n_jobs,
            )
        except ModelConfigurationError:
            raise TrainingPipelineError(
                TrainingErrorCode.EFFECTIVE_CONFIGURATION_MISMATCH,
                "Pipeline construction failed.",
                stage="pipeline_construction",
                safe_context={"fold_id": expected_fid, "model_type": model_type},
            ) from None

        if _internal_bundle_hook is not None:
            bundle = _internal_bundle_hook(expected_fid, bundle)

        fresh_prep_ok = all(bundle.preprocessing is not prev for prev in live_preprocessors) and all(
            bundle.pipeline is not prev for prev in live_pipelines
        )
        fresh_est_ok = all(bundle.estimator is not prev for prev in live_estimators)
        if not fresh_prep_ok or not fresh_est_ok:
            raise TrainingPipelineError(
                TrainingErrorCode.PRE_FITTED_COMPONENT_DETECTED,
                "Reused pipeline/estimator detected.",
                stage="lifecycle_verification",
                safe_context={"fold_id": expected_fid, "model_type": model_type},
            )

        res_id = f"{execution_id}__fold_{expected_fid}__{os.getpid()}"
        gate_out = execute_pre_fit_verification_gate(
            fold_id=expected_fid,
            bundle=bundle,
            validated_config=validated_config,
            weighting_resolution=weighting_resolution,
            execution_context=execution_context,
            reservation_id=res_id,
            execution_id=execution_id,
            allow_nonfitting_orchestration=is_nonfitting_sim,
        )
        eff_sha = gate_out["effective_verification"]["effective_config_sha256"]
        expected_fold_fp = gate_out["expected_fold_resolved_fingerprint"]
        if reference_effective_sha is None:
            reference_effective_sha = eff_sha
        elif eff_sha != reference_effective_sha:
            raise TrainingPipelineError(
                TrainingErrorCode.EFFECTIVE_CONFIGURATION_MISMATCH,
                "Effective configuration drifted across folds.",
                stage="effective_configuration_verification",
                safe_context={"fold_id": expected_fid, "model_type": model_type},
            )

        finalized_ledger_snapshot = None
        prediction_op_id = ""
        reserved_ledger_snapshot = gate_out.get("reserved_ledger_snapshot")

        expected_fold_identities[expected_fid] = ExpectedFoldIdentity(
            fold_id=expected_fid,
            ordered_held_out_indices=tuple(int(x) for x in ho_idx.tolist()),
            dataset_canonical_fingerprint=dataset_context.canonical_dataset_fingerprint,
            split_fingerprint=split_collection.split_fingerprint,
            requested_config_fingerprint=validated_config.config_fingerprint,
            fold_resolved_fingerprint=expected_fold_fp,
            effective_config_sha256=eff_sha,
            prediction_source="derived_from_threshold_gte_0.5",
        )

        live_pipelines.append(bundle.pipeline)
        live_preprocessors.append(bundle.preprocessing)
        live_estimators.append(bundle.estimator)

        ledger_target = (
            Path(execution_context.ledger_path)
            if execution_context.ledger_path is not None
            else DEFAULT_ASSIGNMENT_LEDGER_PATH
        )
        fold_state: _ControlledFoldExecutionState | None = None
        if not is_nonfitting_sim:
            fold_state = _ControlledFoldExecutionState(
                execution_id=execution_id,
                model_type=model_type,
                fold_id=expected_fid,
                reservation_id=res_id,
                authorization_reference=execution_context.authorization_reference,
                dataset_canonical_fingerprint=dataset_context.canonical_dataset_fingerprint,
                split_fingerprint=split_collection.split_fingerprint,
                requested_config_fingerprint=validated_config.config_fingerprint,
                fold_resolved_fingerprint=expected_fold_fp,
                effective_config_sha256=eff_sha,
                ledger_target=ledger_target,
                pipeline_obj_id=id(bundle.pipeline),
                estimator_obj_id=id(bundle.estimator),
                reserved=(
                    reserved_ledger_snapshot is not None
                    and reserved_ledger_snapshot.reservations.get(res_id, {}).get("status") == "PENDING"
                ),
            )
            _ACTIVE_CONTROLLED_FOLD_STATES[id(fold_state)] = fold_state

        try:
            if is_nonfitting_sim:
                try:
                    bundle.preprocessing.fit(X_tr)
                    X_ho_t = bundle.preprocessing.transform(X_ho)
                    if not np.all(np.isfinite(X_ho_t)):
                        raise ValueError("Non-finite transformed output")
                    total_pre_fits += 1
                except TrainingPipelineError:
                    raise
                except Exception as exc:
                    raise TrainingPipelineError(
                        TrainingErrorCode.PREPROCESSING_FAILURE,
                        f"Non-fitting preprocessing failed ({type(exc).__name__}).",
                        stage="preprocessing_transform",
                        safe_context={"fold_id": expected_fid},
                    ) from None

                try:
                    classes, raw_proba, raw_est_pred = _internal_nonfitting_double_predictor(expected_fid, X_ho_t, ho_idx)  # type: ignore[misc]
                except TrainingPipelineError:
                    raise
                except Exception as exc:
                    raise TrainingPipelineError(
                        TrainingErrorCode.PREDICTION_FAILURE,
                        f"Non-fitting double failed ({type(exc).__name__}).",
                        stage="held_out_prediction",
                        safe_context={"fold_id": expected_fid},
                    ) from None
            else:
                assert fold_state is not None
                if not fold_state.reserved:
                    raise TrainingPipelineError(
                        TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                        "Missing verified PENDING ledger reservation prior to fitting.",
                        stage="fit_budget",
                        safe_context={"fold_id": expected_fid, "model_type": model_type},
                    )
                fit_seq = budget_tracker.reserve_attempt(model_type=model_type, fold_id=expected_fid, run_label=run_label)
                try:
                    bundle.pipeline.fit(X_tr, y_tr.to_numpy(dtype=np.int64, copy=True))
                    budget_tracker.finalize_attempt(fit_seq, status="COMPLETED")
                    finalized_ledger_snapshot = finalize_ledger_reservation(
                        ledger_target, reservation_id=res_id, final_status="SUCCEEDED"
                    )
                    fold_state.fit_completed = True
                    fold_state.finalized = (
                        finalized_ledger_snapshot is not None
                        and finalized_ledger_snapshot.reservations.get(res_id, {}).get("status") == "SUCCEEDED"
                    )
                except TrainingPipelineError:
                    budget_tracker.finalize_attempt(fit_seq, status="FAILED")
                    try:
                        finalize_ledger_reservation(ledger_target, reservation_id=res_id, final_status="FAILED")
                    except TrainingPipelineError:
                        pass
                    raise
                except Exception as exc:
                    budget_tracker.finalize_attempt(fit_seq, status="FAILED")
                    try:
                        finalize_ledger_reservation(ledger_target, reservation_id=res_id, final_status="FAILED")
                    except TrainingPipelineError:
                        pass
                    raise TrainingPipelineError(
                        TrainingErrorCode.ESTIMATOR_FITTING_FAILURE,
                        f"Pipeline fitting failed ({type(exc).__name__}).",
                        stage="estimator_fit",
                        safe_context={"fold_id": expected_fid, "model_type": model_type},
                    ) from None
                total_pre_fits += 1
                total_est_fits += 1

                est_step = bundle.estimator
                try:
                    X_ho_t = bundle.preprocessing.transform(X_ho)
                    if not np.all(np.isfinite(X_ho_t)):
                        raise ValueError("Non-finite held-out transform output")
                except TrainingPipelineError:
                    raise
                except Exception as exc:
                    raise TrainingPipelineError(
                        TrainingErrorCode.PREPROCESSING_FAILURE,
                        f"Held-out preprocessing transform failed ({type(exc).__name__}).",
                        stage="preprocessing_transform",
                        safe_context={"fold_id": expected_fid},
                    ) from None

                ct_step = bundle.preprocessing.named_steps.get("column_transformer")
                cf_step = bundle.preprocessing.named_steps.get("constant_filter")
                pre_var_names: tuple[str, ...] = (
                    tuple(str(x) for x in ct_step.get_feature_names_out()) if ct_step is not None else ()
                )
                if cf_step is not None and pre_var_names:
                    sup = cf_step.get_support()
                    post_var_names = tuple(nm for nm, keep in zip(pre_var_names, sup) if keep)
                    removed_const = tuple(nm for nm, keep in zip(pre_var_names, sup) if not keep)
                else:
                    post_var_names = pre_var_names
                    removed_const = ()
                fold_preprocessing_diagnostics.append(
                    {
                        "fold_id": expected_fid,
                        "preprocessing_profile": validated_config.preprocessing_profile.value,
                        "train_row_count": int(len(tr_idx)),
                        "held_out_row_count": int(len(ho_idx)),
                        "pre_variance_feature_count": len(pre_var_names),
                        "post_variance_feature_count": int(X_ho_t.shape[1]),
                        "removed_constant_features": list(removed_const),
                        "transformed_dtype": str(X_ho_t.dtype),
                        "held_out_all_finite": bool(np.all(np.isfinite(X_ho_t))),
                    }
                )

                try:
                    classes = getattr(bundle.pipeline, "classes_", getattr(est_step, "classes_", None))
                    raw_proba = est_step.predict_proba(X_ho_t)
                    raw_est_pred = est_step.predict(X_ho_t)
                    prediction_op_id = f"pred_{expected_fid}_{res_id}_{time.perf_counter_ns()}"
                    fold_state.prediction_completed = True
                    fold_state.prediction_op_id = prediction_op_id
                except TrainingPipelineError:
                    raise
                except Exception as exc:
                    raise TrainingPipelineError(
                        TrainingErrorCode.PREDICTION_FAILURE,
                        f"Held-out estimator prediction failed ({type(exc).__name__}).",
                        stage="held_out_prediction",
                        safe_context={"fold_id": expected_fid, "model_type": model_type},
                    ) from None

            try:
                validated_classes = validate_binary_class_labels(classes)
                pos_probs = extract_positive_class_probabilities(
                    raw_proba,
                    classes=validated_classes,
                    expected_sample_count=len(ho_idx),
                    row_sum_tolerance=DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
                )
                validated_est_preds = validate_binary_predicted_labels(raw_est_pred, expected_sample_count=len(ho_idx))
                approved_preds = derive_binary_predictions_from_probabilities(
                    pos_probs, decision_threshold=APPROVED_DECISION_THRESHOLD
                )
                discrepancy_count = int(np.sum(validated_est_preds != approved_preds))

                if is_nonfitting_sim:
                    fold_rec = TrustedFoldPredictionRecord.create_synthetic_nonfitting_test_record(
                        fold_id=expected_fid,
                        dataset_canonical_fingerprint=dataset_context.canonical_dataset_fingerprint,
                        split_fingerprint=split_collection.split_fingerprint,
                        requested_config_fingerprint=validated_config.config_fingerprint,
                        effective_config_sha256=eff_sha,
                        fold_resolved_fingerprint=expected_fold_fp,
                        held_out_indices=ho_idx,
                        y_prob_positive=pos_probs,
                        prediction_source="derived_from_threshold_gte_0.5",
                    )
                else:
                    assert fold_state is not None
                    idx_tup = tuple(int(x) for x in ho_idx.tolist())
                    prob_tup = tuple(float(x) for x in pos_probs.tolist())
                    pred_tup = tuple(int(x) for x in approved_preds.tolist())
                    fold_state.values_binding_sha256 = _compute_values_binding_digest(idx_tup, prob_tup, pred_tup)
                    cap_id = _verify_execution_owned_issuance_authority(
                        fold_state=fold_state,
                        execution_id=execution_id,
                        model_type=model_type,
                        fold_id=expected_fid,
                        reservation_id=res_id,
                        finalized_ledger_snapshot=finalized_ledger_snapshot,
                        pipeline=bundle.pipeline,
                        estimator=bundle.estimator,
                        dataset_canonical_fingerprint=dataset_context.canonical_dataset_fingerprint,
                        split_fingerprint=split_collection.split_fingerprint,
                        requested_config_fingerprint=validated_config.config_fingerprint,
                        fold_resolved_fingerprint=expected_fold_fp,
                        effective_config_sha256=eff_sha,
                        ordered_indices=idx_tup,
                        ordered_probs=prob_tup,
                        ordered_preds=pred_tup,
                    )
                    encoded, rec_digest = _canonical_fold_record_payload_and_digest(
                        fold_id=int(expected_fid),
                        dataset_canonical_fingerprint=dataset_context.canonical_dataset_fingerprint,
                        split_fingerprint=split_collection.split_fingerprint,
                        requested_config_fingerprint=validated_config.config_fingerprint,
                        effective_config_sha256=eff_sha,
                        fold_resolved_fingerprint=expected_fold_fp,
                        ordered_held_out_indices=idx_tup,
                        ordered_y_prob_positive=prob_tup,
                        ordered_y_pred=pred_tup,
                        sample_count=len(idx_tup),
                        prediction_source="derived_from_threshold_gte_0.5",
                        metric_definition_protocol_version=METRIC_DEFINITION_PROTOCOL_VERSION,
                        record_provenance_kind=TRUSTED_FOLD_RECORD_PROVENANCE,
                        reservation_id=res_id,
                        issuance_capability_id=cap_id,
                    )
                    # Genuine HMAC signing occurs exclusively inline inside execute_grouped_training_folds
                    genuine_tag = hmac.new(_EXECUTION_OWNED_GENUINE_HMAC_KEY, encoded, hashlib.sha256).hexdigest()
                    fold_rec = TrustedFoldPredictionRecord(
                        fold_id=int(expected_fid),
                        dataset_canonical_fingerprint=dataset_context.canonical_dataset_fingerprint,
                        split_fingerprint=split_collection.split_fingerprint,
                        requested_config_fingerprint=validated_config.config_fingerprint,
                        effective_config_sha256=eff_sha,
                        fold_resolved_fingerprint=expected_fold_fp,
                        ordered_held_out_indices=idx_tup,
                        ordered_y_prob_positive=prob_tup,
                        ordered_y_pred=pred_tup,
                        sample_count=len(idx_tup),
                        prediction_source="derived_from_threshold_gte_0.5",
                        metric_definition_protocol_version=METRIC_DEFINITION_PROTOCOL_VERSION,
                        record_provenance_kind=TRUSTED_FOLD_RECORD_PROVENANCE,
                        reservation_id=res_id,
                        issuance_capability_id=cap_id,
                        record_digest=rec_digest,
                        _internal_hmac_tag=genuine_tag,
                    )
            except MetricValidationError as exc:
                raise TrainingPipelineError(
                    TrainingErrorCode.PREDICTION_FAILURE,
                    f"Held-out prediction validation failed ({exc.code.value}).",
                    stage="prediction_validation",
                    safe_context={"fold_id": expected_fid, "model_type": model_type},
                ) from None
            except TrainingPipelineError:
                raise
            except Exception as exc:
                raise TrainingPipelineError(
                    TrainingErrorCode.PREDICTION_FAILURE,
                    f"Trusted record issuance failed ({type(exc).__name__}).",
                    stage="prediction_validation",
                    safe_context={"fold_id": expected_fid, "model_type": model_type},
                ) from None
        finally:
            if fold_state is not None:
                fold_state.revoke()

        trusted_fold_records.append(fold_rec)
        if _internal_fold_artifact_hook is not None and not is_nonfitting_sim:
            _internal_fold_artifact_hook(
                {
                    "fold_id": expected_fid,
                    "pipeline": bundle.pipeline,
                    "X_held_out": X_ho,
                    "held_out_indices": ho_idx,
                    "train_row_count": int(len(tr_idx)),
                    "held_out_row_count": int(len(ho_idx)),
                    "train_patient_count": int(len(tr_patients)),
                    "held_out_patient_count": int(len(ho_patients)),
                    "y_prob_positive": pos_probs,
                    "y_pred": approved_preds,
                    "reservation_id": res_id,
                    "requested_config_fingerprint": validated_config.config_fingerprint,
                    "fold_resolved_fingerprint": expected_fold_fp,
                    "effective_config_sha256": eff_sha,
                    "fold_record_digest": fold_rec.record_digest,
                    "transformed_feature_names": list(post_var_names),
                    "removed_constant_features": list(removed_const),
                    "preprocessing_diagnostic": fold_preprocessing_diagnostics[-1],
                }
            )
        fold_execution_meta.append(
            {
                "fold_id": expected_fid,
                "train_row_count": int(len(tr_idx)),
                "held_out_row_count": int(len(ho_idx)),
                "train_patient_count": int(len(tr_patients)),
                "held_out_patient_count": int(len(ho_patients)),
                "row_overlap_count": row_overlap,
                "patient_overlap_count": pat_overlap,
                "discrepancy_count": discrepancy_count,
                "eff_sha": eff_sha,
                "fold_resolved_fp": expected_fold_fp,
                "fold_rec": fold_rec,
            }
        )

    try:
        oof_bundle, fold_evals = assemble_and_evaluate_trusted_oof_from_records(
            dataset_context=dataset_context,
            split_collection=split_collection,
            fold_records=trusted_fold_records,
            expected_config_fingerprint=validated_config.config_fingerprint,
            expected_effective_config_sha256=reference_effective_sha or "",
            expected_fold_identities=expected_fold_identities,
            allow_synthetic_nonfitting_test=is_nonfitting_sim,
        )
    except MetricValidationError as exc:
        raise TrainingPipelineError(
            TrainingErrorCode.OOF_ALIGNMENT_FAILURE,
            f"Trusted record OOF assembly failed ({exc.code.value}).",
            stage="oof_aggregation",
        ) from None
    except TrainingPipelineError:
        raise
    except Exception as exc:
        raise TrainingPipelineError(
            TrainingErrorCode.OOF_ALIGNMENT_FAILURE,
            f"Unexpected OOF assembly failure ({type(exc).__name__}).",
            stage="oof_aggregation",
        ) from None

    fold_records: list[FoldExecutionRecord] = []
    for meta, fev in zip(fold_execution_meta, fold_evals):
        fold_records.append(
            FoldExecutionRecord(
                fold_id=meta["fold_id"],
                model_type=model_type,
                train_row_count=meta["train_row_count"],
                held_out_row_count=meta["held_out_row_count"],
                train_patient_count=meta["train_patient_count"],
                held_out_patient_count=meta["held_out_patient_count"],
                row_overlap_count=meta["row_overlap_count"],
                patient_overlap_count=meta["patient_overlap_count"],
                requested_config_fingerprint=validated_config.config_fingerprint,
                fold_resolved_fingerprint=meta["fold_resolved_fp"],
                effective_config_sha256=meta["eff_sha"],
                preprocessing_profile=validated_config.preprocessing_profile.value,
                weighting_policy=weighting_resolution.validated_policy.value,
                resolved_weighting_value=weighting_resolution.resolved_constructor_param_value,
                fresh_preprocessing_verified=True,
                fresh_estimator_verified=True,
                effective_config_verified=True,
                preprocessing_fit_count=1,
                estimator_fit_count=0 if is_nonfitting_sim else 1,
                held_out_transform_count=1,
                held_out_predict_count=1,
                estimator_predict_discrepancy_count=meta["discrepancy_count"],
                prediction_source=fev.prediction_source,
                prediction_validation_passed=True,
                metric_calculation_passed=True,
                oof_assignment_verified=True,
                fold_record_digest=meta["fold_rec"].record_digest,
                evaluation_summary=fev.to_sanitized_dict(),
            )
        )

    duration = max(0.0, time.perf_counter() - t0)
    lifecycle_summary = {
        "total_folds_executed": EXPECTED_N_SPLITS,
        "preprocessing_fit_count": total_pre_fits,
        "estimator_fit_count": total_est_fits,
        "held_out_transform_count": EXPECTED_N_SPLITS,
        "held_out_predict_count": EXPECTED_N_SPLITS,
        "all_five_preprocessors_distinct_live_objects": len({id(p) for p in live_preprocessors}) == EXPECTED_N_SPLITS
        and all(live_preprocessors[i] is not live_preprocessors[j] for i in range(5) for j in range(i + 1, 5)),
        "all_five_estimators_distinct_live_objects": all(
            live_estimators[i] is not live_estimators[j] for i in range(5) for j in range(i + 1, 5)
        ),
        "nonfitting_simulation_mode": is_nonfitting_sim,
        "fold_preprocessing_diagnostics": list(fold_preprocessing_diagnostics),
        "calibration_fitting_invoked": False,
        "threshold_optimization_invoked": False,
        "early_stopping_on_held_out_invoked": False,
        "mlflow_activated": False,
        "artifacts_serialized": False,
    }

    return ResearchTrainingResult.build_from_verified_bundle(
        campaign_id=request.campaign_id,
        trial_id=request.trial_id,
        model_type=model_type,
        validated_hyperparameters=dict(validated_config.validated_hyperparameters),
        validated_config_fingerprint=validated_config.config_fingerprint,
        effective_config_sha256=reference_effective_sha or "",
        dataset_provenance=dataset_context.provenance_mode,
        dataset_scope=dataset_context.dataset_scope,
        dataset_canonical_fingerprint=dataset_context.canonical_dataset_fingerprint,
        split_fingerprint=split_collection.split_fingerprint,
        cv_protocol_version=split_collection.cv_protocol_version,
        preprocessing_profile=validated_config.preprocessing_profile.value,
        contract_profile_id=validated_config.contract_profile_id,
        weighting_policy=weighting_resolution.validated_policy.value,
        resolved_weighting_value=weighting_resolution.resolved_constructor_param_value,
        fold_records=fold_records,
        oof_bundle=oof_bundle,
        fit_lifecycle_summary=lifecycle_summary,
        duration_seconds=duration,
        authorization_reference=execution_context.authorization_reference or APPROVED_M1_A16_NO_FIT_AUTH_REFERENCE,
        is_simulation_only=is_nonfitting_sim,
    )
