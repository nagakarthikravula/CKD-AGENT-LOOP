"""Phase 9 (M1-A21) authorization-gated baseline execution, calibration bins, and landmark diagnostics.

Establishes scientifically meaningful baseline comparisons on the approved V2 development dataset
(`data/datasets/train.csv`, split `v2-sgkf5-dev-1.0` / `904a117d...`) without modifying or
refitting the three preserved M1-A20 primary models.

Strict isolation guarantees:
- Only `dummy_prior` and `egfr_only_logistic_regression` are permitted.
- Primary models (`logistic_regression`, `random_forest`, `xgboost`) are rejected here.
- Baseline records use a separate execution-owned HMAC key and distinct provenance/result classes
  (`TRUSTED_BASELINE_FOLD_EXECUTION` / `GENUINE_BASELINE_REFERENCE_RESULT`) with all candidate,
  model-selection, official-evaluation, and production-lineage flags permanently `False`.
- No patient IDs, row-level inputs, transformed matrices, prediction arrays, fitted objects, or
  signing secrets are exported.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.dummy import DummyClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ml.config import AUTHORIZED_DEV_DATASET_RELPATH, EXPECTED_RAW_TRAIN_SHA256
from ml.cross_validation import (
    CV_PROTOCOL_VERSION,
    EXPECTED_N_SPLITS,
    GroupedCVSplitCollection,
    build_grouped_cv_splits,
    validate_grouped_cv_splits,
)
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.metric_aggregation import GroupedCVAggregationResult, aggregate_grouped_cv_metrics
from ml.metric_validation import (
    APPROVED_DECISION_THRESHOLD,
    APPROVED_THRESHOLD_RULE,
    DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
    MetricErrorCode,
    MetricValidationError,
    derive_binary_predictions_from_probabilities,
    extract_positive_class_probabilities,
    validate_binary_class_labels,
    validate_binary_predicted_labels,
    validate_binary_target_labels,
    validate_positive_class_probability_vector,
)
from ml.metrics import (
    METRIC_DEFINITION_PROTOCOL_VERSION,
    RESEARCH_PROVENANCE_MODE,
    BinaryEvaluationResult,
    evaluate_binary_predictions,
)
from ml.preprocessing import PREPROCESSING_PROTOCOL_VERSION
from ml.research_dataset import (
    EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
    EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
    RESEARCH_DATASET_SCOPE,
    ResearchDatasetContext,
    init_access_telemetry,
    load_research_development_dataset,
    verify_trusted_actual_context_provenance,
)
from ml.stage8e_verification import (
    EXPECTED_STAGE8E_FOLD_NEGATIVES,
    EXPECTED_STAGE8E_FOLD_POSITIVES,
    EXPECTED_STAGE8E_NEGATIVES,
    EXPECTED_STAGE8E_PATIENTS,
    EXPECTED_STAGE8E_POSITIVES,
    EXPECTED_STAGE8E_ROWS,
    EXPECTED_STAGE8E_SPLIT_FINGERPRINT,
)
from ml.training_accounting import (
    DEFAULT_ASSIGNMENT_LEDGER_PATH,
    GENUINE_LEDGER_SCOPE,
    M1_A21_AUTHORIZATION_REFERENCE,
    M1_A21_R01_AUTHORIZATION_REFERENCE,
    AssignmentFitLedgerSnapshot,
    finalize_ledger_reservation,
    load_assignment_ledger,
    predictive_fit_observer,
    reserve_fit_in_ledger,
    resolve_authorization_fit_allowance,
)
from ml.training_validation import (
    TrainingErrorCode,
    TrainingPipelineError,
)

PHASE9_AUTHORIZATION_REFERENCE = M1_A21_AUTHORIZATION_REFERENCE
PHASE9_R01_AUTHORIZATION_REFERENCE = M1_A21_R01_AUTHORIZATION_REFERENCE
PHASE9_CAMPAIGN_ID = "cmp_m1a21_p9"
PHASE9_R01_DUMMY_EXECUTION_ID = "cmp_m1a21_p9r01__trial_p9_dummy_prior__principal"
ALLOWED_PHASE9_ACTIVE_AUTH_REFS: frozenset[str] = frozenset(
    {PHASE9_AUTHORIZATION_REFERENCE, PHASE9_R01_AUTHORIZATION_REFERENCE}
)
PHASE9_MAX_RUN_SECONDS = 1200.0
PHASE9_MAX_CUMULATIVE_SECONDS = 2400.0
PHASE9_MAX_ATTEMPTS_PER_BASELINE = 5
PHASE9_MAX_TOTAL_ATTEMPTS = 10

PHASE9_BASELINE_MODEL_IDS: tuple[str, ...] = (
    "dummy_prior",
    "egfr_only_logistic_regression",
)
APPROVED_SINGLE_EGFR_FEATURE = "latest_egfr"
EXPECTED_PHASE9_SPLIT_FINGERPRINT = EXPECTED_STAGE8E_SPLIT_FINGERPRINT
EXPECTED_PHASE9_LANDMARKS: tuple[int, ...] = (0, 6, 12)

RESULT_CLASS_BASELINE_REFERENCE = "GENUINE_BASELINE_REFERENCE_RESULT"
BASELINE_TRUSTED_RECORD_PROVENANCE = "TRUSTED_BASELINE_FOLD_EXECUTION"

EXPIRED_OR_NON_PHASE9_REFS: frozenset[str] = frozenset(
    {
        "M1-A10-FINAL-AUTH-01",
        "M1-A11-AUTH-01",
        "M1-A12-SYNTHETIC-ONLY-01",
        "M1-A13-SYNTHETIC-METRICS-ONLY-01",
        "M1-A14-STAGE8ABC-SYNTHETIC-ONLY-01",
        "M1-A15-FOCUSED-REMEDIATION-NO-PREDICTIVE-FIT-01",
        "M1-A16-FINAL-CONTROL-CLOSURE-NO-PREDICTIVE-FIT-01",
        "M1-A18-PHASE8C-BOUNDED-SYNTHETIC-15FIT-01",
        "M1-A19-STAGE8D-V2-DEVELOPMENT-PREPROCESSING-ONLY-01",
        "M1-A20-STAGE8E-V2-DEVELOPMENT-15FIT-01",
        "PHASE5_SYNTHETIC_CLI",
    }
)

FIXED_PHASE9_BASELINE_SPECS: dict[str, dict[str, Any]] = {
    "dummy_prior": {
        "model_type": "dummy_prior",
        "trial_id": "trial_p9_dummy_prior",
        "execution_id": f"{PHASE9_CAMPAIGN_ID}__trial_p9_dummy_prior__principal",
        "estimator_class": "sklearn.dummy.DummyClassifier",
        "hyperparameters": {"strategy": "prior"},
        "selected_features": [],
        "input_policy": "deterministic_constant_zero_column_no_features",
        "preprocessing_description": "none (constant 0.0 float64 dummy design matrix of shape (n, 1))",
        "weighting_policy": "none",
        "class_weight": None,
        "random_state": None,
        "decision_threshold": APPROVED_DECISION_THRESHOLD,
        "calibration_method": "none",
        "max_fit_attempts": PHASE9_MAX_ATTEMPTS_PER_BASELINE,
    },
    "egfr_only_logistic_regression": {
        "model_type": "egfr_only_logistic_regression",
        "trial_id": "trial_p9_egfr_lr_bal",
        "execution_id": f"{PHASE9_CAMPAIGN_ID}__trial_p9_egfr_lr_bal__principal",
        "estimator_class": "sklearn.linear_model.LogisticRegression",
        "hyperparameters": {
            "C": 1.0,
            "logical_penalty": "l2",
            "l1_ratio": 0.0,
            "penalty_mapping_note": "M1-P3-001 (sklearn 1.9.1): penalty='l2' maps to l1_ratio=0.0",
            "solver": "liblinear",
            "class_weight": "balanced",
            "max_iter": 2000,
            "random_state": 42,
        },
        "selected_features": [APPROVED_SINGLE_EGFR_FEATURE],
        "input_policy": "single_approved_current_landmark_egfr_feature",
        "preprocessing_description": (
            "SimpleImputer(strategy='median', add_indicator=False) -> StandardScaler() fit on train fold only"
        ),
        "weighting_policy": "balanced",
        "class_weight": "balanced",
        "random_state": 42,
        "decision_threshold": APPROVED_DECISION_THRESHOLD,
        "calibration_method": "none",
        "max_fit_attempts": PHASE9_MAX_ATTEMPTS_PER_BASELINE,
    },
}

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# Execution-owned process-local HMAC key strictly for Phase 9 baseline records (NEVER exported).
_EXECUTION_OWNED_BASELINE_HMAC_KEY: bytes = os.urandom(32)


def compute_baseline_config_fingerprint(baseline_type: str) -> str:
    """Deterministic SHA-256 fingerprint of an immutable fixed Phase 9 baseline specification."""
    if baseline_type not in FIXED_PHASE9_BASELINE_SPECS:
        raise TrainingPipelineError(
            TrainingErrorCode.UNSUPPORTED_MODEL,
            f"Unsupported Phase 9 baseline_type: {baseline_type!r}.",
            stage="request_validation",
        )
    raw = json.dumps(FIXED_PHASE9_BASELINE_SPECS[baseline_type], sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _verify_baseline_record_hmac_tag(encoded: bytes, tag: str) -> bool:
    if not isinstance(encoded, (bytes, bytearray)) or not isinstance(tag, str) or not _SHA256_RE.fullmatch(tag):
        return False
    expected = hmac.new(_EXECUTION_OWNED_BASELINE_HMAC_KEY, bytes(encoded), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, tag)


@dataclass
class Phase9AuthorizationHandle:
    """Explicit closeable Phase 9 V2 development dataset-access handle."""

    authorization_reference: str
    state: str = "ACTIVE"
    closed_reason: str | None = None

    def close(self, *, reason: str = "PHASE9_COMPLETED") -> None:
        if self.state != "CLOSED":
            self.state = "CLOSED"
            self.closed_reason = str(reason)


def create_phase9_authorization_handle(*, authorization_reference: str) -> Phase9AuthorizationHandle:
    if authorization_reference not in ALLOWED_PHASE9_ACTIVE_AUTH_REFS:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Invalid authorization_reference for Phase 9 handle creation.",
        )
    return Phase9AuthorizationHandle(authorization_reference=authorization_reference, state="ACTIVE")


def load_phase9_authorized_research_dataset(
    *,
    research_mode_enabled: bool = False,
    phase9_data_authorized: bool = False,
    authorization_reference: str | None = None,
    authorization_handle: Phase9AuthorizationHandle | None = None,
    verification_pass_label: str = "PHASE9_BASELINE_V2",
    access_telemetry: dict[str, Any] | None = None,
) -> ResearchDatasetContext:
    """Fail-closed Phase 9 loader permitting ONLY pinned data/datasets/train.csv."""
    telem = access_telemetry if access_telemetry is not None else init_access_telemetry()
    telem.update(init_access_telemetry())

    if research_mode_enabled is not True:
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Phase 9 dataset access requires explicit research_mode_enabled=True.",
        )
    if (
        phase9_data_authorized is not True
        or not isinstance(authorization_reference, str)
        or authorization_reference in EXPIRED_OR_NON_PHASE9_REFS
        or authorization_reference.startswith("SIMULATION_")
        or authorization_reference not in ALLOWED_PHASE9_ACTIVE_AUTH_REFS
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Phase 9 dataset access denied: valid M1-A21/M1-A21-R01 authorization reference required.",
        )
    if (
        not isinstance(authorization_handle, Phase9AuthorizationHandle)
        or authorization_handle.authorization_reference != authorization_reference
        or authorization_handle.state != "ACTIVE"
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_ACCESS_DENIED,
            "Phase 9 dataset access denied: missing or closed Phase9AuthorizationHandle.",
        )

    ctx = load_research_development_dataset(
        project_root=_REPO_ROOT,
        config_relpath="configs/ml/development.yaml",
        research_mode_enabled=True,
        actual_data_authorized=True,
        authorization_reference=authorization_reference,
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
            "Phase 9 dataset context must enforce non-production research provenance.",
        )
    verify_trusted_actual_context_provenance(ctx)
    rep = ctx.validation_report
    if (
        ctx.row_count != EXPECTED_STAGE8E_ROWS
        or ctx.patient_count != EXPECTED_STAGE8E_PATIENTS
        or rep.target_distribution
        != {"positive_1": EXPECTED_STAGE8E_POSITIVES, "negative_0": EXPECTED_STAGE8E_NEGATIVES}
    ):
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
            "Phase 9 dataset row, patient, or class distribution disagreed with approved V2 baseline.",
        )
    if APPROVED_SINGLE_EGFR_FEATURE not in ctx.X.columns:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            f"Approved single eGFR predictor {APPROVED_SINGLE_EGFR_FEATURE!r} missing from dataset features.",
        )
    return ctx


def validate_phase9_grouped_cv_splits(
    ctx: ResearchDatasetContext,
) -> tuple[GroupedCVSplitCollection, dict[str, Any]]:
    """Build and verify canonical 5-fold patient-grouped CV splits for Phase 9 baselines."""
    verify_trusted_actual_context_provenance(ctx)
    splits = build_grouped_cv_splits(ctx)
    diag = validate_grouped_cv_splits(splits, dataset_context=ctx)
    if splits.split_fingerprint != EXPECTED_PHASE9_SPLIT_FINGERPRINT or len(splits.folds) != EXPECTED_N_SPLITS:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
            "Phase 9 split fingerprint or fold count disagreed with approved M1-A20 split identity.",
        )
    pos_counts = tuple(int(f.diagnostics.held_out_positive_count) for f in splits.folds)
    neg_counts = tuple(int(f.diagnostics.held_out_negative_count) for f in splits.folds)
    if pos_counts != EXPECTED_STAGE8E_FOLD_POSITIVES or neg_counts != EXPECTED_STAGE8E_FOLD_NEGATIVES:
        raise DataPipelineError(
            DataErrorCode.DATA_SOURCE_IDENTITY_MISMATCH,
            "Phase 9 per-fold class counts disagreed with approved M1-A20 split identity.",
        )
    return splits, diag


def validate_phase9_baseline_authorization(
    *,
    authorization_reference: str | None,
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    required_remaining_fits: int = 1,
    baseline_type: str | None = None,
) -> dict[str, Any]:
    """Validate active M1-A21 baseline authorization against live genuine ledger state (fail closed)."""
    if (
        not isinstance(authorization_reference, str)
        or authorization_reference in EXPIRED_OR_NON_PHASE9_REFS
        or authorization_reference.startswith("SIMULATION_")
        or authorization_reference not in ALLOWED_PHASE9_ACTIVE_AUTH_REFS
    ):
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Phase 9 baseline execution requires exact M1-A21/M1-A21-R01 authorization reference.",
            stage="authorization",
            safe_context={"access_state": "REJECTED_BEFORE_ACCESS"},
        )
    if baseline_type is not None and baseline_type not in PHASE9_BASELINE_MODEL_IDS:
        raise TrainingPipelineError(
            TrainingErrorCode.UNSUPPORTED_MODEL,
            "Primary models and unknown estimators are strictly excluded from Phase 9 baseline runner.",
            stage="authorization",
            safe_context={"access_state": "REJECTED_BEFORE_ACCESS"},
        )
    if isinstance(required_remaining_fits, bool) or not isinstance(required_remaining_fits, int) or required_remaining_fits < 1:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Invalid required_remaining_fits bound.",
            stage="authorization",
        )
    resolved_path = Path(ledger_path).resolve(strict=False)
    snap: AssignmentFitLedgerSnapshot = load_assignment_ledger(
        resolved_path,
        expected_authorization_reference=authorization_reference,
    )
    if snap.ledger_scope != GENUINE_LEDGER_SCOPE or snap.authorization_state != "ACTIVE":
        raise TrainingPipelineError(
            TrainingErrorCode.AUTHORIZATION_DENIED,
            "Phase 9 genuine ledger authorization is not ACTIVE.",
            stage="ledger_validation",
            safe_context={"access_state": "REJECTED_BEFORE_ACCESS"},
        )
    policy_allow = resolve_authorization_fit_allowance(authorization_reference)
    bk = snap.compute_allowance_breakdown()
    if policy_allow != PHASE9_MAX_TOTAL_ATTEMPTS or bk["effective_remaining"] < required_remaining_fits:
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "Insufficient Phase 9 baseline predictive fit allowance remaining.",
            stage="ledger_validation",
            safe_context={
                "budget_used": snap.total_cumulative_used,
                "budget_limit": snap.original_assignment_ceiling,
            },
        )
    return {
        "authorization_reference": authorization_reference,
        "ledger_path": str(resolved_path),
        "ledger_scope": snap.ledger_scope,
        "authorization_state": snap.authorization_state,
        "policy_allowance": policy_allow,
        "effective_predictive_fit_allowance": int(bk["effective_remaining"]),
        "remaining_assignment_ceiling": int(bk["remaining_assignment"]),
        "remaining_authorization_allowance": int(bk["remaining_authorization"]),
        "total_cumulative_used": snap.total_cumulative_used,
        "original_assignment_ceiling": snap.original_assignment_ceiling,
    }


def _canonical_baseline_record_payload_and_digest(
    *,
    baseline_type: str,
    fold_id: int,
    dataset_canonical_fingerprint: str,
    split_fingerprint: str,
    config_fingerprint: str,
    ordered_held_out_indices: tuple[int, ...],
    ordered_y_prob_positive: tuple[float, ...],
    ordered_y_pred: tuple[int, ...],
    sample_count: int,
    reservation_id: str,
    execution_id: str,
) -> tuple[bytes, str]:
    payload = {
        "baseline_type": baseline_type,
        "fold_id": int(fold_id),
        "dataset_canonical_fingerprint": dataset_canonical_fingerprint,
        "split_fingerprint": split_fingerprint,
        "config_fingerprint": config_fingerprint,
        "ordered_held_out_indices": list(ordered_held_out_indices),
        "ordered_y_prob_positive": [float(x) for x in ordered_y_prob_positive],
        "ordered_y_pred": [int(x) for x in ordered_y_pred],
        "sample_count": int(sample_count),
        "prediction_source": "derived_from_threshold_gte_0.5",
        "metric_definition_protocol_version": METRIC_DEFINITION_PROTOCOL_VERSION,
        "record_provenance_kind": BASELINE_TRUSTED_RECORD_PROVENANCE,
        "result_class": RESULT_CLASS_BASELINE_REFERENCE,
        "reservation_id": reservation_id,
        "execution_id": execution_id,
        "eligible_for_trained_candidate": False,
        "eligible_for_model_selection": False,
        "eligible_for_official_evaluation": False,
        "production_lineage_eligible": False,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return encoded, hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class BaselineFoldPredictionRecord:
    """Immutable Phase 9 baseline reference fold prediction record (never primary-candidate eligible)."""

    baseline_type: str
    fold_id: int
    dataset_canonical_fingerprint: str
    split_fingerprint: str
    config_fingerprint: str
    ordered_held_out_indices: tuple[int, ...]
    ordered_y_prob_positive: tuple[float, ...]
    ordered_y_pred: tuple[int, ...]
    sample_count: int
    reservation_id: str
    execution_id: str
    payload_sha256: str
    _hmac_tag: str
    record_provenance_kind: str = BASELINE_TRUSTED_RECORD_PROVENANCE
    result_class: str = RESULT_CLASS_BASELINE_REFERENCE
    eligible_for_trained_candidate: bool = False
    eligible_for_model_selection: bool = False
    eligible_for_official_evaluation: bool = False
    production_lineage_eligible: bool = False

    def __post_init__(self) -> None:
        if (
            self.baseline_type not in PHASE9_BASELINE_MODEL_IDS
            or self.record_provenance_kind != BASELINE_TRUSTED_RECORD_PROVENANCE
            or self.result_class != RESULT_CLASS_BASELINE_REFERENCE
            or self.eligible_for_trained_candidate is not False
            or self.eligible_for_model_selection is not False
            or self.eligible_for_official_evaluation is not False
            or self.production_lineage_eligible is not False
        ):
            raise MetricValidationError(
                MetricErrorCode.INVALID_OOF_COVERAGE,
                "BaselineFoldPredictionRecord cannot claim primary candidate, selection, official, or production eligibility.",
            )

    def verify_integrity(self) -> bool:
        encoded, digest = _canonical_baseline_record_payload_and_digest(
            baseline_type=self.baseline_type,
            fold_id=self.fold_id,
            dataset_canonical_fingerprint=self.dataset_canonical_fingerprint,
            split_fingerprint=self.split_fingerprint,
            config_fingerprint=self.config_fingerprint,
            ordered_held_out_indices=self.ordered_held_out_indices,
            ordered_y_prob_positive=self.ordered_y_prob_positive,
            ordered_y_pred=self.ordered_y_pred,
            sample_count=self.sample_count,
            reservation_id=self.reservation_id,
            execution_id=self.execution_id,
        )
        return hmac.compare_digest(digest, self.payload_sha256) and _verify_baseline_record_hmac_tag(
            encoded, self._hmac_tag
        )


def compute_reliability_bins(
    y_true: Any,
    y_prob_positive: Any,
    *,
    num_bins: int = 10,
) -> dict[str, Any]:
    """Compute diagnostic equal-width reliability-diagram bin statistics (zero calibrator fitting)."""
    y_t = validate_binary_target_labels(y_true).astype(np.float64)
    p_pos = validate_positive_class_probability_vector(y_prob_positive, expected_sample_count=len(y_t))
    n = len(y_t)
    edges = np.linspace(0.0, 1.0, num_bins + 1)
    bins: list[dict[str, Any]] = []
    ece = 0.0
    mce = 0.0
    non_empty = 0

    for b in range(num_bins):
        low = float(edges[b])
        high = float(edges[b + 1])
        if b < num_bins - 1:
            mask = (p_pos >= low) & (p_pos < high)
            label = f"[{low:.1f}, {high:.1f})"
        else:
            mask = (p_pos >= low) & (p_pos <= high)
            label = f"[{low:.1f}, {high:.1f}]"
        cnt = int(np.sum(mask))
        if cnt == 0:
            bins.append(
                {
                    "bin_index": b,
                    "lower_edge": low,
                    "upper_edge": high,
                    "bin_label": label,
                    "count": 0,
                    "proportion_of_total": 0.0,
                    "mean_predicted_probability": None,
                    "observed_positive_proportion": None,
                    "abs_calibration_gap": None,
                    "non_empty": False,
                }
            )
            continue
        non_empty += 1
        obs_rate = float(np.mean(y_t[mask]))
        mean_prob = float(np.mean(p_pos[mask]))
        gap = abs(obs_rate - mean_prob)
        ece += (cnt / n) * gap
        if gap > mce:
            mce = gap
        bins.append(
            {
                "bin_index": b,
                "lower_edge": low,
                "upper_edge": high,
                "bin_label": label,
                "count": cnt,
                "proportion_of_total": float(cnt / n),
                "mean_predicted_probability": mean_prob,
                "observed_positive_proportion": obs_rate,
                "abs_calibration_gap": gap,
                "non_empty": True,
            }
        )

    return {
        "method": "none",
        "num_bins": int(num_bins),
        "sample_count": int(n),
        "non_empty_bins": non_empty,
        "reconstructed_ece": float(min(max(ece, 0.0), 1.0)),
        "reconstructed_mce": float(min(max(mce, 0.0), 1.0)),
        "bins": bins,
        "diagnostic_only": True,
    }


def compute_landmark_diagnostics(
    *,
    y_true: np.ndarray,
    y_prob_positive: np.ndarray,
    y_pred: np.ndarray,
    prediction_months: np.ndarray,
    split_fingerprint: str,
) -> dict[str, Any]:
    """Evaluate verified pooled baseline OOF predictions stratified by prediction_month."""
    months = np.asarray(prediction_months, dtype=np.int64)
    if len(months) != len(y_true):
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            "prediction_months length mismatch in landmark diagnostics.",
        )
    unique_months = tuple(sorted(int(m) for m in np.unique(months)))
    by_landmark: dict[str, Any] = {}
    for m in unique_months:
        mask = months == m
        ev = evaluate_binary_predictions(
            y_true=y_true[mask],
            y_pred=y_pred[mask],
            y_prob_positive=y_prob_positive[mask],
            decision_threshold=APPROVED_DECISION_THRESHOLD,
            derive_predictions_from_probabilities=False,
            evaluation_scope="development_cv_oof",
            fold_index=None,
            split_fingerprint=split_fingerprint,
        )
        by_landmark[str(m)] = {
            "prediction_month": m,
            "sample_count": int(ev.sample_count),
            "positive_count": int(ev.positive_count),
            "negative_count": int(ev.negative_count),
            "positive_prevalence": float(ev.positive_count / ev.sample_count),
            "metrics": dict(ev.metrics),
            "confusion_matrix": dict(ev.confusion_matrix),
            "calibration_summary": dict(ev.calibration_summary),
            "undefined_metric_reasons": dict(ev.undefined_metric_reasons),
            "slice_type": "landmark_prediction_month",
        }
    return {
        "observed_prediction_months": list(unique_months),
        "total_rows_covered": int(sum(v["sample_count"] for v in by_landmark.values())),
        "by_landmark": by_landmark,
    }


def _build_fresh_baseline_estimator(baseline_type: str) -> Any:
    if baseline_type == "dummy_prior":
        return DummyClassifier(strategy="prior")
    if baseline_type == "egfr_only_logistic_regression":
        return Pipeline(
            steps=[
                ("imputer", SimpleImputer(strategy="median", add_indicator=False)),
                ("scaler", StandardScaler()),
                (
                    "estimator",
                    LogisticRegression(
                        C=1.0,
                        l1_ratio=0.0,
                        solver="liblinear",
                        class_weight="balanced",
                        max_iter=2000,
                        random_state=42,
                    ),
                ),
            ]
        )
    raise TrainingPipelineError(
        TrainingErrorCode.UNSUPPORTED_MODEL,
        f"Unsupported Phase 9 baseline_type: {baseline_type!r}.",
        stage="pipeline_construction",
    )


def _assert_unfitted_baseline(est: Any) -> None:
    if hasattr(est, "classes_") or hasattr(est, "class_prior_"):
        raise TrainingPipelineError(
            TrainingErrorCode.PRE_FITTED_COMPONENT_DETECTED,
            "Baseline estimator appears pre-fitted.",
            stage="pipeline_construction",
        )
    if isinstance(est, Pipeline):
        for _, step in est.steps:
            if any(hasattr(step, attr) for attr in ("statistics_", "mean_", "scale_", "coef_", "classes_")):
                raise TrainingPipelineError(
                    TrainingErrorCode.PRE_FITTED_COMPONENT_DETECTED,
                    "Baseline pipeline step appears pre-fitted.",
                    stage="pipeline_construction",
                )


def _extract_prediction_months(ctx: ResearchDatasetContext) -> np.ndarray:
    """Resolve prediction_month column strictly from authorized V2 metadata/features without exporting IDs."""
    for source_df in (ctx.metadata, ctx.X):
        if source_df is not None and "prediction_month" in source_df.columns:
            vals = source_df["prediction_month"].to_numpy(dtype=np.int64, copy=True)
            if len(vals) == ctx.row_count:
                return vals
    raise TrainingPipelineError(
        TrainingErrorCode.INVALID_DATASET_CONTEXT,
        "Required prediction_month column unavailable for Phase 9 landmark diagnostics.",
        stage="dataset_validation",
    )


def resolve_phase9_execution_id(baseline_type: str, authorization_reference: str) -> str:
    """Resolve distinct execution_id so R01 dummy_prior never collides with original consumed fold 0."""
    if baseline_type == "dummy_prior" and authorization_reference == PHASE9_R01_AUTHORIZATION_REFERENCE:
        return PHASE9_R01_DUMMY_EXECUTION_ID
    return str(FIXED_PHASE9_BASELINE_SPECS[baseline_type]["execution_id"])


def execute_phase9_baseline_cv(
    *,
    baseline_type: str,
    authorization_reference: str,
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
    dataset_context: ResearchDatasetContext,
    splits: GroupedCVSplitCollection,
    max_run_seconds: float = PHASE9_MAX_RUN_SECONDS,
) -> dict[str, Any]:
    """Execute one approved Phase 9 baseline across all 5 patient-grouped folds (5 genuine fits)."""
    if baseline_type not in FIXED_PHASE9_BASELINE_SPECS:
        raise TrainingPipelineError(
            TrainingErrorCode.UNSUPPORTED_MODEL,
            "Only dummy_prior and egfr_only_logistic_regression are permitted in Phase 9.",
            stage="request_validation",
        )
    if (
        isinstance(max_run_seconds, bool)
        or not isinstance(max_run_seconds, (int, float))
        or not (0.0 < float(max_run_seconds) <= PHASE9_MAX_RUN_SECONDS)
    ):
        raise TrainingPipelineError(
            TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
            "max_run_seconds exceeds Phase 9 per-baseline ceiling.",
            stage="authorization",
        )
    verify_trusted_actual_context_provenance(dataset_context)
    if splits.split_fingerprint != EXPECTED_PHASE9_SPLIT_FINGERPRINT or len(splits.folds) != EXPECTED_N_SPLITS:
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_GROUPED_SPLIT,
            "Split identity mismatch in Phase 9 baseline execution.",
            stage="split_validation",
        )
    auth_diag = validate_phase9_baseline_authorization(
        authorization_reference=authorization_reference,
        ledger_path=ledger_path,
        required_remaining_fits=PHASE9_MAX_ATTEMPTS_PER_BASELINE,
        baseline_type=baseline_type,
    )

    spec = FIXED_PHASE9_BASELINE_SPECS[baseline_type]
    execution_id = resolve_phase9_execution_id(baseline_type, authorization_reference)
    config_fp = compute_baseline_config_fingerprint(baseline_type)
    y_all = dataset_context.y.to_numpy(dtype=np.int64, copy=True)
    prediction_months = _extract_prediction_months(dataset_context)
    ledger_target = Path(ledger_path).resolve(strict=False)

    if baseline_type == "egfr_only_logistic_regression":
        if APPROVED_SINGLE_EGFR_FEATURE not in dataset_context.X.columns:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_DATASET_CONTEXT,
                "latest_egfr missing from dataset features.",
                stage="dataset_validation",
            )
        egfr_series = dataset_context.X[APPROVED_SINGLE_EGFR_FEATURE]
        egfr_feature_df = pd.DataFrame({APPROVED_SINGLE_EGFR_FEATURE: egfr_series.to_numpy(dtype=np.float64, copy=True)})
        egfr_global_missing = int(egfr_feature_df[APPROVED_SINGLE_EGFR_FEATURE].isna().sum())
    else:
        egfr_feature_df = None
        egfr_global_missing = 0

    t0 = time.perf_counter()
    fold_records: list[BaselineFoldPredictionRecord] = []
    fold_evals: list[BinaryEvaluationResult] = []
    fold_summaries: list[dict[str, Any]] = []
    fold_diagnostics: list[dict[str, Any]] = []
    reserved_ids: list[str] = []

    with predictive_fit_observer(max_permitted_predictive_fits=PHASE9_MAX_ATTEMPTS_PER_BASELINE) as fit_obs:
        for fold in splits.folds:
            if (time.perf_counter() - t0) > float(max_run_seconds):
                raise TrainingPipelineError(
                    TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                    "Cooperative per-baseline wall-clock limit exceeded during Phase 9 CV.",
                    stage="estimator_fit",
                    safe_context={"fold_id": int(fold.fold_id)},
                )
            fid = int(fold.fold_id)
            tr_idx = np.asarray(fold.train_indices, dtype=np.int64)
            va_idx = np.asarray(fold.held_out_indices, dtype=np.int64)
            y_tr = y_all[tr_idx]
            y_va = y_all[va_idx]
            tr_pos = int(np.sum(y_tr == 1))
            tr_neg = int(len(y_tr) - tr_pos)
            tr_prev = float(tr_pos / len(y_tr))

            if baseline_type == "dummy_prior":
                X_tr: Any = np.zeros((len(tr_idx), 1), dtype=np.float64)
                X_va: Any = np.zeros((len(va_idx), 1), dtype=np.float64)
                fold_diag_extra: dict[str, Any] = {
                    "input_shape_train": [int(X_tr.shape[0]), int(X_tr.shape[1])],
                    "input_shape_val": [int(X_va.shape[0]), int(X_va.shape[1])],
                    "input_contains_patient_or_target_info": False,
                    "constant_input_verified_all_zero": bool(np.all(X_tr == 0.0) and np.all(X_va == 0.0)),
                }
            else:
                assert egfr_feature_df is not None
                X_tr = egfr_feature_df.iloc[tr_idx].copy()
                X_va = egfr_feature_df.iloc[va_idx].copy()
                if list(X_tr.columns) != [APPROVED_SINGLE_EGFR_FEATURE] or list(X_va.columns) != [APPROVED_SINGLE_EGFR_FEATURE]:
                    raise TrainingPipelineError(
                        TrainingErrorCode.INVALID_TRAINING_REQUEST,
                        "egfr_only_logistic_regression input columns violated single-feature restriction.",
                        stage="preprocessing_validation",
                        safe_context={"fold_id": fid},
                    )
                fold_diag_extra = {
                    "selected_columns": list(X_tr.columns),
                    "train_missing_count": int(X_tr[APPROVED_SINGLE_EGFR_FEATURE].isna().sum()),
                    "val_missing_count": int(X_va[APPROVED_SINGLE_EGFR_FEATURE].isna().sum()),
                    "missing_indicator_added": False,
                }

            est = _build_fresh_baseline_estimator(baseline_type)
            _assert_unfitted_baseline(est)

            reservation_id = f"{execution_id}__fold{fid}"
            reserve_fit_in_ledger(
                ledger_target,
                reservation_id=reservation_id,
                execution_id=execution_id,
                model_type=baseline_type,
                fold_id=fid,
                caller_execution_limit=PHASE9_MAX_ATTEMPTS_PER_BASELINE,
            )
            reserved_ids.append(reservation_id)

            fold_t0 = time.perf_counter()
            try:
                est.fit(X_tr, y_tr)
            except Exception:
                finalize_ledger_reservation(ledger_target, reservation_id=reservation_id, final_status="FAILED")
                raise TrainingPipelineError(
                    TrainingErrorCode.ESTIMATOR_FITTING_FAILURE,
                    "Phase 9 baseline fit failed.",
                    stage="estimator_fit",
                    safe_context={"fold_id": fid},
                ) from None
            fold_fit_s = round(time.perf_counter() - fold_t0, 6)
            finalize_ledger_reservation(ledger_target, reservation_id=reservation_id, final_status="SUCCEEDED")

            # Verify persisted SUCCEEDED reservation before issuing record
            persisted = load_assignment_ledger(
                ledger_target,
                expected_authorization_reference=authorization_reference,
            )
            res_entry = persisted.reservations.get(reservation_id)
            if (
                not isinstance(res_entry, dict)
                or res_entry.get("status") != "SUCCEEDED"
                or res_entry.get("execution_id") != execution_id
                or res_entry.get("model_type") != baseline_type
                or res_entry.get("fold_id") != fid
            ):
                raise TrainingPipelineError(
                    TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                    "Persisted baseline reservation verification failed.",
                    stage="fit_budget",
                    safe_context={"fold_id": fid},
                )

            if baseline_type == "dummy_prior":
                classes = validate_binary_class_labels(est.classes_)
                raw_proba = est.predict_proba(X_va)
                pos_probs = extract_positive_class_probabilities(
                    raw_proba,
                    classes=classes,
                    expected_sample_count=len(va_idx),
                    row_sum_tolerance=DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
                )
                if not np.allclose(pos_probs, tr_prev, rtol=0.0, atol=1e-12):
                    raise TrainingPipelineError(
                        TrainingErrorCode.PREDICTION_FAILURE,
                        "dummy_prior predicted probability did not match training-fold prevalence.",
                        stage="prediction_validation",
                        safe_context={"fold_id": fid},
                    )
                fold_diag_extra["fitted_class_prior"] = [float(x) for x in est.class_prior_]
                fold_diag_extra["train_prevalence_matches_predicted_prob"] = True
                fold_diag_extra["predicted_positive_probability_constant"] = float(pos_probs[0])
            else:
                est_step = est.named_steps["estimator"]
                classes = validate_binary_class_labels(est_step.classes_)
                raw_proba = est.predict_proba(X_va)
                pos_probs = extract_positive_class_probabilities(
                    raw_proba,
                    classes=classes,
                    expected_sample_count=len(va_idx),
                    row_sum_tolerance=DEFAULT_PROBABILITY_ROW_SUM_TOLERANCE,
                )
                imp = est.named_steps["imputer"]
                sc = est.named_steps["scaler"]
                fold_diag_extra["fitted_train_median"] = float(imp.statistics_[0])
                fold_diag_extra["fitted_train_mean"] = float(sc.mean_[0])
                fold_diag_extra["fitted_train_scale"] = float(sc.scale_[0])
                fold_diag_extra["fitted_coef_latest_egfr"] = float(est_step.coef_[0][0])
                fold_diag_extra["fitted_intercept"] = float(est_step.intercept_[0])
                fold_diag_extra["n_features_in"] = int(est_step.n_features_in_)

            derived_preds = derive_binary_predictions_from_probabilities(
                pos_probs, decision_threshold=APPROVED_DECISION_THRESHOLD
            )
            validate_binary_predicted_labels(derived_preds, expected_sample_count=len(va_idx))

            ordered_idx_t = tuple(int(i) for i in va_idx)
            ordered_prob_t = tuple(float(p) for p in pos_probs)
            ordered_pred_t = tuple(int(c) for c in derived_preds)
            encoded, payload_sha = _canonical_baseline_record_payload_and_digest(
                baseline_type=baseline_type,
                fold_id=fid,
                dataset_canonical_fingerprint=dataset_context.canonical_dataset_fingerprint,
                split_fingerprint=splits.split_fingerprint,
                config_fingerprint=config_fp,
                ordered_held_out_indices=ordered_idx_t,
                ordered_y_prob_positive=ordered_prob_t,
                ordered_y_pred=ordered_pred_t,
                sample_count=len(va_idx),
                reservation_id=reservation_id,
                execution_id=execution_id,
            )
            hmac_tag = hmac.new(_EXECUTION_OWNED_BASELINE_HMAC_KEY, encoded, hashlib.sha256).hexdigest()
            rec = BaselineFoldPredictionRecord(
                baseline_type=baseline_type,
                fold_id=fid,
                dataset_canonical_fingerprint=dataset_context.canonical_dataset_fingerprint,
                split_fingerprint=splits.split_fingerprint,
                config_fingerprint=config_fp,
                ordered_held_out_indices=ordered_idx_t,
                ordered_y_prob_positive=ordered_prob_t,
                ordered_y_pred=ordered_pred_t,
                sample_count=len(va_idx),
                reservation_id=reservation_id,
                execution_id=execution_id,
                payload_sha256=payload_sha,
                _hmac_tag=hmac_tag,
            )
            if not rec.verify_integrity():
                raise TrainingPipelineError(
                    TrainingErrorCode.OOF_ALIGNMENT_FAILURE,
                    "Issued baseline fold prediction record failed HMAC verification.",
                    stage="oof_assembly",
                    safe_context={"fold_id": fid},
                )
            fold_records.append(rec)

            fold_ev = evaluate_binary_predictions(
                y_true=y_va,
                y_pred=derived_preds,
                y_prob_positive=pos_probs,
                decision_threshold=APPROVED_DECISION_THRESHOLD,
                derive_predictions_from_probabilities=False,
                evaluation_scope="development_cv_fold",
                fold_index=fid,
                split_fingerprint=splits.split_fingerprint,
            )
            fold_evals.append(fold_ev)
            fold_summaries.append(
                {
                    "fold_id": fid,
                    "reservation_id": reservation_id,
                    "train_rows": int(len(tr_idx)),
                    "held_out_rows": int(len(va_idx)),
                    "train_positive_count": tr_pos,
                    "train_negative_count": tr_neg,
                    "train_prevalence": tr_prev,
                    "held_out_positive_count": int(np.sum(y_va == 1)),
                    "held_out_negative_count": int(np.sum(y_va == 0)),
                    "fit_duration_seconds": fold_fit_s,
                    "payload_sha256": payload_sha,
                    "record_provenance_kind": BASELINE_TRUSTED_RECORD_PROVENANCE,
                    "result_class": RESULT_CLASS_BASELINE_REFERENCE,
                    "hmac_verified_in_worker": True,
                    "eligible_for_trained_candidate": False,
                    "evaluation": fold_ev.to_sanitized_dict(),
                }
            )
            fold_diagnostics.append({"fold_id": fid, **fold_diag_extra})

    # Exact OOF verification & assembly from verified BaselineFoldPredictionRecords
    total_n = dataset_context.row_count
    oof_probs = np.full(total_n, np.nan, dtype=np.float64)
    oof_preds = np.full(total_n, -1, dtype=np.int64)
    seen_mask = np.zeros(total_n, dtype=bool)
    for rec in fold_records:
        if not rec.verify_integrity():
            raise TrainingPipelineError(
                TrainingErrorCode.OOF_ALIGNMENT_FAILURE,
                "Baseline record integrity check failed during OOF assembly.",
                stage="oof_assembly",
                safe_context={"fold_id": rec.fold_id},
            )
        idx_arr = np.asarray(rec.ordered_held_out_indices, dtype=np.int64)
        if np.any(seen_mask[idx_arr]):
            raise TrainingPipelineError(
                TrainingErrorCode.OOF_ALIGNMENT_FAILURE,
                "Duplicate held-out index detected during baseline OOF assembly.",
                stage="oof_assembly",
                safe_context={"fold_id": rec.fold_id},
            )
        seen_mask[idx_arr] = True
        oof_probs[idx_arr] = np.asarray(rec.ordered_y_prob_positive, dtype=np.float64)
        oof_preds[idx_arr] = np.asarray(rec.ordered_y_pred, dtype=np.int64)

    if not bool(np.all(seen_mask)) or not bool(np.all(np.isfinite(oof_probs))) or bool(np.any(oof_preds < 0)):
        raise TrainingPipelineError(
            TrainingErrorCode.OOF_ALIGNMENT_FAILURE,
            "Baseline OOF assembly failed complete bijection check.",
            stage="oof_assembly",
        )

    grouped_agg: GroupedCVAggregationResult = aggregate_grouped_cv_metrics(
        fold_evals,
        expected_n_splits=EXPECTED_N_SPLITS,
        expected_cv_protocol_version=CV_PROTOCOL_VERSION,
        expected_split_fingerprint=splits.split_fingerprint,
    )
    if grouped_agg.total_sample_count != total_n:
        raise TrainingPipelineError(
            TrainingErrorCode.OOF_ALIGNMENT_FAILURE,
            "Grouped CV aggregation total sample count disagreed with dataset row count.",
            stage="oof_aggregation",
        )
    pooled_eval: BinaryEvaluationResult = evaluate_binary_predictions(
        y_true=y_all,
        y_pred=oof_preds,
        y_prob_positive=oof_probs,
        decision_threshold=APPROVED_DECISION_THRESHOLD,
        derive_predictions_from_probabilities=False,
        evaluation_scope="development_cv_oof",
        fold_index=None,
        split_fingerprint=splits.split_fingerprint,
    )

    reliability = compute_reliability_bins(y_all, oof_probs, num_bins=10)
    cal_ece = float(pooled_eval.calibration_summary["expected_calibration_error"])
    cal_mce = float(pooled_eval.calibration_summary["maximum_calibration_error"])
    if not (
        math.isclose(reliability["reconstructed_ece"], cal_ece, abs_tol=1e-12)
        and math.isclose(reliability["reconstructed_mce"], cal_mce, abs_tol=1e-12)
    ):
        raise TrainingPipelineError(
            TrainingErrorCode.METRIC_VALIDATION_FAILURE,
            "Reliability-bin ECE/MCE disagreed with pooled calibration_summary.",
            stage="oof_aggregation",
        )

    landmark_diag = compute_landmark_diagnostics(
        y_true=y_all,
        y_prob_positive=oof_probs,
        y_pred=oof_preds,
        prediction_months=prediction_months,
        split_fingerprint=splits.split_fingerprint,
    )

    total_elapsed = round(time.perf_counter() - t0, 6)
    oof_sha = hashlib.sha256(
        json.dumps(
            {"n": int(total_n), "positive_count": int(np.sum(y_all == 1)), "split_fingerprint": splits.split_fingerprint},
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    # Clean aggregate probability distribution summary (no row-level arrays)
    prob_summary = {
        "min": float(np.min(oof_probs)),
        "max": float(np.max(oof_probs)),
        "mean": float(np.mean(oof_probs)),
        "std": float(np.std(oof_probs, ddof=0)),
        "unique_value_count": int(len(np.unique(oof_probs))),
        "predicted_positive_count": int(np.sum(oof_preds == 1)),
        "predicted_negative_count": int(np.sum(oof_preds == 0)),
    }

    return {
        "baseline_type": baseline_type,
        "execution_id": execution_id,
        "trial_id": spec["trial_id"],
        "campaign_id": PHASE9_CAMPAIGN_ID,
        "authorization_reference": authorization_reference,
        "authorization_verified_before": auth_diag,
        "baseline_specification": dict(spec),
        "config_fingerprint": config_fp,
        "result_class": RESULT_CLASS_BASELINE_REFERENCE,
        "record_provenance_kind": BASELINE_TRUSTED_RECORD_PROVENANCE,
        "provenance_mode": RESEARCH_PROVENANCE_MODE,
        "eligible_for_trained_candidate": False,
        "eligible_for_model_selection": False,
        "eligible_for_official_evaluation": False,
        "production_lineage_eligible": False,
        "dataset_identity": {
            "path": AUTHORIZED_DEV_DATASET_RELPATH,
            "raw_sha256": dataset_context.raw_source_sha256,
            "raw_size_bytes": dataset_context.raw_source_size_bytes,
            "canonical_fingerprint": dataset_context.canonical_dataset_fingerprint,
            "row_count": dataset_context.row_count,
            "patient_count": dataset_context.patient_count,
            "positive_count": int(np.sum(y_all == 1)),
            "negative_count": int(np.sum(y_all == 0)),
            "split_fingerprint": splits.split_fingerprint,
            "cv_protocol_version": CV_PROTOCOL_VERSION,
            "preprocessing_protocol_version": PREPROCESSING_PROTOCOL_VERSION,
            "egfr_global_missing_count": egfr_global_missing if baseline_type == "egfr_only_logistic_regression" else None,
        },
        "fit_observer_telemetry": fit_obs.to_dict(),
        "reserved_reservation_ids": reserved_ids,
        "training_duration_seconds": total_elapsed,
        "oof_verification_summary": {
            "total_rows_expected": int(total_n),
            "total_rows_assembled": int(np.sum(seen_mask)),
            "exact_bijection_verified": True,
            "zero_duplicate_indices": True,
            "zero_missing_indices": True,
            "all_five_records_hmac_verified_in_worker": True,
            "probability_distribution_summary": prob_summary,
            "metadata_digest_sha256": oof_sha,
            "row_level_predictions_exported": False,
        },
        "fold_summaries": fold_summaries,
        "fold_diagnostics": fold_diagnostics,
        "grouped_cv_aggregation": grouped_agg.to_sanitized_dict(),
        "pooled_oof_evaluation": pooled_eval.to_sanitized_dict(),
        "reliability_bins": reliability,
        "landmark_diagnostics": landmark_diag,
    }
