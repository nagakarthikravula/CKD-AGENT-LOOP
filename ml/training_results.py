"""Typed sanitized Phase 8 research training result & execution-controlled fold record (P8-A15-05/06, A16.9)."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from dataclasses import dataclass
from typing import Any

from ml.contracts_proposal import FoldSummaryMetrics, MetricsReport
from ml.metric_validation import (
    APPROVED_DECISION_THRESHOLD,
    APPROVED_THRESHOLD_RULE,
    MetricErrorCode,
    MetricValidationError,
    derive_binary_predictions_from_probabilities,
    validate_binary_predicted_labels,
    validate_positive_class_probability_vector,
)
from ml.metrics import METRIC_DEFINITION_PROTOCOL_VERSION, RESEARCH_PROVENANCE_MODE
from ml.training_validation import (
    TRAINING_PIPELINE_PROTOCOL_VERSION,
    TrainingErrorCode,
    TrainingPipelineError,
)

# Synthetic/diagnostic non-fitting HMAC key ONLY; CANNOT verify or sign TRUSTED_FOLD_EXECUTION (P8-A17-01)
_SYNTHETIC_NONFITTING_HMAC_KEY: bytes = os.urandom(32)

TRUSTED_FOLD_RECORD_PROVENANCE = "TRUSTED_FOLD_EXECUTION"
SYNTHETIC_NONFITTING_RECORD_PROVENANCE = "SYNTHETIC_NON_FITTING_TEST_RECORD"

RESULT_CLASS_GENUINE_PREDICTIVE = "GENUINE_PREDICTIVE_RESEARCH_RESULT"
RESULT_CLASS_SIMULATION_ONLY = "NONFITTING_ORCHESTRATION_SIMULATION"
RESULT_CLASS_DIAGNOSTIC_ONLY = "EVALUATION_DIAGNOSTIC_ONLY"

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")

LIFECYCLE_STATE_ORDER: tuple[str, ...] = (
    "REQUEST_VALIDATED",
    "FOLD_CONTEXT_VALIDATED",
    "CONFIGURATION_VERIFIED",
    "FIT_RESERVED",
    "FIT_COMPLETED",
    "HELD_OUT_PREDICTION_COMPLETED",
    "PREDICTIONS_VALIDATED",
    "TRUSTED_RECORD_ISSUED",
)


@dataclass(frozen=True)
class ExpectedFoldIdentity:
    """Internally controlled expected per-fold verification identity mapping (P8-A15-05)."""

    fold_id: int
    ordered_held_out_indices: tuple[int, ...]
    dataset_canonical_fingerprint: str
    split_fingerprint: str
    requested_config_fingerprint: str
    fold_resolved_fingerprint: str
    effective_config_sha256: str
    prediction_source: str

    def __post_init__(self) -> None:
        if isinstance(self.fold_id, bool) or not isinstance(self.fold_id, int) or not (0 <= self.fold_id < 5):
            raise MetricValidationError(MetricErrorCode.INVALID_FOLD_IDENTIFIER, "Invalid expected fold_id.")
        for fp_name, fp_val in (
            ("dataset_canonical_fingerprint", self.dataset_canonical_fingerprint),
            ("split_fingerprint", self.split_fingerprint),
            ("requested_config_fingerprint", self.requested_config_fingerprint),
            ("fold_resolved_fingerprint", self.fold_resolved_fingerprint),
            ("effective_config_sha256", self.effective_config_sha256),
        ):
            if not isinstance(fp_val, str) or not _SHA256_HEX_RE.fullmatch(fp_val):
                raise MetricValidationError(
                    MetricErrorCode.INCONSISTENT_SPLIT_IDENTITY,
                    f"ExpectedFoldIdentity.{fp_name} must be a non-null 64-char SHA-256 hex digest.",
                    safe_context={"fold_id": self.fold_id},
                )


def _canonical_fold_record_payload_and_digest(
    *,
    fold_id: int,
    dataset_canonical_fingerprint: str,
    split_fingerprint: str,
    requested_config_fingerprint: str,
    effective_config_sha256: str,
    fold_resolved_fingerprint: str | None,
    ordered_held_out_indices: tuple[int, ...],
    ordered_y_prob_positive: tuple[float, ...],
    ordered_y_pred: tuple[int, ...],
    sample_count: int,
    prediction_source: str,
    metric_definition_protocol_version: str,
    record_provenance_kind: str,
    reservation_id: str,
    issuance_capability_id: str,
) -> tuple[bytes, str]:
    """Build deterministic canonical payload bytes and SHA-256 digest ONLY (no HMAC signing)."""
    payload = {
        "fold_id": fold_id,
        "dataset_canonical_fingerprint": dataset_canonical_fingerprint,
        "split_fingerprint": split_fingerprint,
        "requested_config_fingerprint": requested_config_fingerprint,
        "effective_config_sha256": effective_config_sha256,
        "fold_resolved_fingerprint": fold_resolved_fingerprint,
        "ordered_held_out_indices": list(ordered_held_out_indices),
        "ordered_y_prob_positive": [float(x) for x in ordered_y_prob_positive],
        "ordered_y_pred": [int(x) for x in ordered_y_pred],
        "sample_count": sample_count,
        "prediction_source": prediction_source,
        "metric_definition_protocol_version": metric_definition_protocol_version,
        "record_provenance_kind": record_provenance_kind,
        "reservation_id": reservation_id,
        "issuance_capability_id": issuance_capability_id,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    return encoded, digest


def _compute_synthetic_nonfitting_hmac(encoded: bytes, *, provenance_kind: str) -> str:
    """Sign ONLY non-genuine synthetic/diagnostic payloads using isolated non-genuine key (P8-A17-01)."""
    if provenance_kind != SYNTHETIC_NONFITTING_RECORD_PROVENANCE:
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            "Synthetic signer permanently refuses non-synthetic provenance kinds.",
        )
    return hmac.new(_SYNTHETIC_NONFITTING_HMAC_KEY, encoded, hashlib.sha256).hexdigest()


class DiagnosticFoldExecutionLifecycle:
    """Diagnostic-only fold lifecycle tracker (cannot establish genuine TRUSTED_FOLD_EXECUTION provenance)."""

    def __init__(
        self,
        *,
        fold_id: int,
        dataset_canonical_fingerprint: str,
        split_fingerprint: str,
        requested_config_fingerprint: str,
        effective_config_sha256: str,
        fold_resolved_fingerprint: str,
        is_simulation_only: bool = True,
    ) -> None:
        self._state = "REQUEST_VALIDATED"
        self._fold_id = int(fold_id)
        self._dataset_fp = dataset_canonical_fingerprint
        self._split_fp = split_fingerprint
        self._req_fp = requested_config_fingerprint
        self._eff_sha = effective_config_sha256
        self._fold_fp = fold_resolved_fingerprint
        self._is_simulation_only = bool(is_simulation_only)
        self._reservation_id: str = ""
        self._prediction_op_id: str = ""

    @property
    def state(self) -> str:
        return self._state

    def mark_fold_context_validated(self, *, fold_id: int) -> None:
        if self._state != "REQUEST_VALIDATED" or int(fold_id) != self._fold_id:
            raise TrainingPipelineError(
                TrainingErrorCode.INCOMPLETE_FOLD_EXECUTION,
                "Invalid diagnostic lifecycle transition to FOLD_CONTEXT_VALIDATED.",
                stage="lifecycle_verification",
                safe_context={"fold_id": self._fold_id},
            )
        self._state = "FOLD_CONTEXT_VALIDATED"

    def mark_configuration_verified(self, *, eff_sha: str, fold_fp: str) -> None:
        if (
            self._state != "FOLD_CONTEXT_VALIDATED"
            or eff_sha != self._eff_sha
            or fold_fp != self._fold_fp
            or not _SHA256_HEX_RE.fullmatch(fold_fp)
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.EFFECTIVE_CONFIGURATION_MISMATCH,
                "Invalid diagnostic lifecycle transition to CONFIGURATION_VERIFIED.",
                stage="effective_configuration_verification",
                safe_context={"fold_id": self._fold_id},
            )
        self._state = "CONFIGURATION_VERIFIED"

    def mark_fit_reserved(self, *, reservation_id: str) -> None:
        if self._state != "CONFIGURATION_VERIFIED" or not isinstance(reservation_id, str) or not reservation_id.strip():
            raise TrainingPipelineError(
                TrainingErrorCode.RESOURCE_BUDGET_EXCEEDED,
                "Invalid diagnostic lifecycle transition to FIT_RESERVED.",
                stage="fit_budget",
                safe_context={"fold_id": self._fold_id},
            )
        self._reservation_id = reservation_id
        self._state = "FIT_RESERVED"

    def mark_fit_completed(self, *, succeeded: bool) -> None:
        """Diagnostic marker only; NEVER confers genuine predictive fit authority (P8-A16-02)."""
        if self._state != "FIT_RESERVED" or not succeeded:
            raise TrainingPipelineError(
                TrainingErrorCode.ESTIMATOR_FITTING_FAILURE,
                "Diagnostic fit completion failed.",
                stage="estimator_fit",
                safe_context={"fold_id": self._fold_id},
            )
        self._state = "FIT_COMPLETED"

    def mark_held_out_prediction_completed(self, *, prediction_op_id: str) -> None:
        if self._state != "FIT_COMPLETED" or not isinstance(prediction_op_id, str) or not prediction_op_id.strip():
            raise TrainingPipelineError(
                TrainingErrorCode.PREDICTION_FAILURE,
                "Diagnostic held-out prediction failed.",
                stage="held_out_prediction",
                safe_context={"fold_id": self._fold_id},
            )
        self._prediction_op_id = prediction_op_id
        self._state = "HELD_OUT_PREDICTION_COMPLETED"

    def mark_predictions_validated(self) -> None:
        if self._state != "HELD_OUT_PREDICTION_COMPLETED":
            raise TrainingPipelineError(
                TrainingErrorCode.PREDICTION_FAILURE,
                "Diagnostic prediction validation failed.",
                stage="prediction_validation",
                safe_context={"fold_id": self._fold_id},
            )
        self._state = "PREDICTIONS_VALIDATED"

    def issue_trusted_fold_record(self, **kwargs: Any) -> TrustedFoldPredictionRecord:
        """Prohibited on public/diagnostic lifecycle (P8-A16-02): cannot mint genuine TRUSTED_FOLD_EXECUTION."""
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            "Public/diagnostic FoldExecutionLifecycle cannot issue genuine TRUSTED_FOLD_EXECUTION provenance.",
            safe_context={"fold_id": self._fold_id},
        )

    def issue_diagnostic_fold_record(
        self,
        *,
        held_out_indices: Any,
        y_prob_positive: Any,
        prediction_source: str = "derived_from_threshold_gte_0.5",
    ) -> TrustedFoldPredictionRecord:
        """Issue explicitly labeled SYNTHETIC_NON_FITTING_TEST_RECORD for diagnostic/simulation use only."""
        if self._state != "PREDICTIONS_VALIDATED":
            raise MetricValidationError(
                MetricErrorCode.INVALID_OOF_COVERAGE,
                "Diagnostic lifecycle must reach PREDICTIONS_VALIDATED before issuing diagnostic record.",
                safe_context={"fold_id": self._fold_id},
            )
        return TrustedFoldPredictionRecord.create_synthetic_nonfitting_test_record(
            fold_id=self._fold_id,
            dataset_canonical_fingerprint=self._dataset_fp,
            split_fingerprint=self._split_fp,
            requested_config_fingerprint=self._req_fp,
            effective_config_sha256=self._eff_sha,
            fold_resolved_fingerprint=self._fold_fp,
            held_out_indices=held_out_indices,
            y_prob_positive=y_prob_positive,
            prediction_source=prediction_source,
        )


# Backward-named alias permanently restricted to diagnostic-only non-genuine semantics (P8-A16-02)
FoldExecutionLifecycle = DiagnosticFoldExecutionLifecycle


@dataclass(frozen=True)
class TrustedFoldPredictionRecord:
    """Immutable internally bound fold prediction record (zero mutable array aliases)."""

    fold_id: int
    dataset_canonical_fingerprint: str
    split_fingerprint: str
    requested_config_fingerprint: str
    effective_config_sha256: str
    fold_resolved_fingerprint: str | None
    ordered_held_out_indices: tuple[int, ...]
    ordered_y_prob_positive: tuple[float, ...]
    ordered_y_pred: tuple[int, ...]
    sample_count: int
    prediction_source: str
    metric_definition_protocol_version: str
    record_provenance_kind: str
    reservation_id: str
    issuance_capability_id: str
    record_digest: str
    _internal_hmac_tag: str

    @classmethod
    def create_from_trusted_execution(cls, **kwargs: Any) -> TrustedFoldPredictionRecord:
        """Disabled for all callers (P8-A16-02/P8-A17-01); genuine issuance occurs inline inside execute_grouped_training_folds."""
        raise MetricValidationError(
            MetricErrorCode.INVALID_OOF_COVERAGE,
            "Direct caller construction of TRUSTED_FOLD_EXECUTION records is prohibited.",
        )

    @classmethod
    def create_synthetic_nonfitting_test_record(
        cls,
        *,
        fold_id: int,
        dataset_canonical_fingerprint: str,
        split_fingerprint: str,
        requested_config_fingerprint: str,
        effective_config_sha256: str,
        held_out_indices: Any,
        y_prob_positive: Any,
        prediction_source: str = "derived_from_threshold_gte_0.5",
        fold_resolved_fingerprint: str | None = None,
    ) -> TrustedFoldPredictionRecord:
        """Separated simulation/non-fitting record constructor (permanently locked to non-genuine provenance)."""
        idx_tup = tuple(int(x) for x in held_out_indices)
        prob_vec = validate_positive_class_probability_vector(y_prob_positive, expected_sample_count=len(idx_tup))
        expected_thresh_preds = derive_binary_predictions_from_probabilities(
            prob_vec, decision_threshold=APPROVED_DECISION_THRESHOLD
        )
        prob_tup = tuple(float(x) for x in prob_vec.tolist())
        pred_tup = tuple(int(x) for x in expected_thresh_preds.tolist())
        sample_cnt = len(idx_tup)
        res_id = "SYNTHETIC_NON_FITTING_SIMULATION"
        cap_id = "NONE_SIMULATION_ONLY"
        encoded, digest = _canonical_fold_record_payload_and_digest(
            fold_id=int(fold_id),
            dataset_canonical_fingerprint=dataset_canonical_fingerprint,
            split_fingerprint=split_fingerprint,
            requested_config_fingerprint=requested_config_fingerprint,
            effective_config_sha256=effective_config_sha256,
            fold_resolved_fingerprint=fold_resolved_fingerprint,
            ordered_held_out_indices=idx_tup,
            ordered_y_prob_positive=prob_tup,
            ordered_y_pred=pred_tup,
            sample_count=sample_cnt,
            prediction_source=prediction_source,
            metric_definition_protocol_version=METRIC_DEFINITION_PROTOCOL_VERSION,
            record_provenance_kind=SYNTHETIC_NONFITTING_RECORD_PROVENANCE,
            reservation_id=res_id,
            issuance_capability_id=cap_id,
        )
        tag = _compute_synthetic_nonfitting_hmac(encoded, provenance_kind=SYNTHETIC_NONFITTING_RECORD_PROVENANCE)
        return cls(
            fold_id=int(fold_id),
            dataset_canonical_fingerprint=dataset_canonical_fingerprint,
            split_fingerprint=split_fingerprint,
            requested_config_fingerprint=requested_config_fingerprint,
            effective_config_sha256=effective_config_sha256,
            fold_resolved_fingerprint=fold_resolved_fingerprint,
            ordered_held_out_indices=idx_tup,
            ordered_y_prob_positive=prob_tup,
            ordered_y_pred=pred_tup,
            sample_count=sample_cnt,
            prediction_source=prediction_source,
            metric_definition_protocol_version=METRIC_DEFINITION_PROTOCOL_VERSION,
            record_provenance_kind=SYNTHETIC_NONFITTING_RECORD_PROVENANCE,
            reservation_id=res_id,
            issuance_capability_id=cap_id,
            record_digest=digest,
            _internal_hmac_tag=tag,
        )

    def verify_integrity(self, *, allow_synthetic_nonfitting_test: bool = False) -> None:
        if (
            not isinstance(self.ordered_held_out_indices, tuple)
            or not isinstance(self.ordered_y_prob_positive, tuple)
            or not isinstance(self.ordered_y_pred, tuple)
        ):
            raise MetricValidationError(
                MetricErrorCode.INVALID_OOF_COVERAGE,
                "TrustedFoldPredictionRecord sequences must be immutable tuples.",
            )
        n = self.sample_count
        if (
            n <= 0
            or len(self.ordered_held_out_indices) != n
            or len(self.ordered_y_prob_positive) != n
            or len(self.ordered_y_pred) != n
        ):
            raise MetricValidationError(
                MetricErrorCode.INVALID_OOF_COVERAGE,
                "TrustedFoldPredictionRecord length mismatch.",
            )
        allowed_kinds = {TRUSTED_FOLD_RECORD_PROVENANCE}
        if allow_synthetic_nonfitting_test:
            allowed_kinds.add(SYNTHETIC_NONFITTING_RECORD_PROVENANCE)
        if self.record_provenance_kind not in allowed_kinds:
            raise MetricValidationError(
                MetricErrorCode.INVALID_OOF_COVERAGE,
                "Fold prediction record lacks permitted provenance kind.",
            )
        if self.record_provenance_kind == TRUSTED_FOLD_RECORD_PROVENANCE:
            if (
                not isinstance(self.fold_resolved_fingerprint, str)
                or not _SHA256_HEX_RE.fullmatch(self.fold_resolved_fingerprint)
                or not self.reservation_id
                or self.reservation_id == "SYNTHETIC_NON_FITTING_SIMULATION"
                or not isinstance(self.issuance_capability_id, str)
                or not _SHA256_HEX_RE.fullmatch(self.issuance_capability_id)
            ):
                raise MetricValidationError(
                    MetricErrorCode.INVALID_OOF_COVERAGE,
                    "TRUSTED_FOLD_EXECUTION record lacks execution-owned SHA-256 bound authority metadata.",
                )

        prob_vec = validate_positive_class_probability_vector(self.ordered_y_prob_positive, expected_sample_count=n)
        pred_vec = validate_binary_predicted_labels(self.ordered_y_pred, expected_sample_count=n)
        expected_thresh_preds = derive_binary_predictions_from_probabilities(
            prob_vec, decision_threshold=APPROVED_DECISION_THRESHOLD
        )
        if pred_vec.tolist() != expected_thresh_preds.tolist():
            raise MetricValidationError(
                MetricErrorCode.INVALID_PREDICTED_LABELS,
                "Fold prediction record predictions disagree with probability threshold derivation.",
            )
        encoded, exp_digest = _canonical_fold_record_payload_and_digest(
            fold_id=self.fold_id,
            dataset_canonical_fingerprint=self.dataset_canonical_fingerprint,
            split_fingerprint=self.split_fingerprint,
            requested_config_fingerprint=self.requested_config_fingerprint,
            effective_config_sha256=self.effective_config_sha256,
            fold_resolved_fingerprint=self.fold_resolved_fingerprint,
            ordered_held_out_indices=self.ordered_held_out_indices,
            ordered_y_prob_positive=self.ordered_y_prob_positive,
            ordered_y_pred=self.ordered_y_pred,
            sample_count=self.sample_count,
            prediction_source=self.prediction_source,
            metric_definition_protocol_version=self.metric_definition_protocol_version,
            record_provenance_kind=self.record_provenance_kind,
            reservation_id=self.reservation_id,
            issuance_capability_id=self.issuance_capability_id,
        )
        if self.record_digest != exp_digest:
            raise MetricValidationError(
                MetricErrorCode.INVALID_OOF_COVERAGE,
                "TrustedFoldPredictionRecord digest verification failed.",
            )
        if self.record_provenance_kind == SYNTHETIC_NONFITTING_RECORD_PROVENANCE:
            exp_tag = _compute_synthetic_nonfitting_hmac(
                encoded, provenance_kind=SYNTHETIC_NONFITTING_RECORD_PROVENANCE
            )
            if not hmac.compare_digest(self._internal_hmac_tag, exp_tag):
                raise MetricValidationError(
                    MetricErrorCode.INVALID_OOF_COVERAGE,
                    "Synthetic fold prediction record HMAC verification failed.",
                )
        else:
            from ml.training_execution import _verify_genuine_record_hmac_tag

            if not _verify_genuine_record_hmac_tag(encoded, self._internal_hmac_tag):
                raise MetricValidationError(
                    MetricErrorCode.INVALID_OOF_COVERAGE,
                    "TrustedFoldPredictionRecord genuine execution HMAC verification failed.",
                )


@dataclass(frozen=True)
class FoldExecutionRecord:
    """Sanitized per-fold fit, validation, and metric lifecycle record (no fitted objects)."""

    fold_id: int
    model_type: str
    train_row_count: int
    held_out_row_count: int
    train_patient_count: int
    held_out_patient_count: int
    row_overlap_count: int
    patient_overlap_count: int
    requested_config_fingerprint: str
    effective_config_sha256: str
    preprocessing_profile: str
    weighting_policy: str
    resolved_weighting_value: Any
    fresh_preprocessing_verified: bool
    fresh_estimator_verified: bool
    effective_config_verified: bool
    preprocessing_fit_count: int
    estimator_fit_count: int
    held_out_transform_count: int
    held_out_predict_count: int
    estimator_predict_discrepancy_count: int
    prediction_source: str
    prediction_validation_passed: bool
    metric_calculation_passed: bool
    oof_assignment_verified: bool
    evaluation_summary: dict[str, Any]
    fold_resolved_fingerprint: str = ""
    fold_record_digest: str = ""

    def to_sanitized_dict(self) -> dict[str, Any]:
        return {
            "fold_id": self.fold_id,
            "model_type": self.model_type,
            "train_row_count": self.train_row_count,
            "held_out_row_count": self.held_out_row_count,
            "train_patient_count": self.train_patient_count,
            "held_out_patient_count": self.held_out_patient_count,
            "row_overlap_count": self.row_overlap_count,
            "patient_overlap_count": self.patient_overlap_count,
            "requested_config_fingerprint": self.requested_config_fingerprint,
            "fold_resolved_fingerprint": self.fold_resolved_fingerprint,
            "effective_config_sha256": self.effective_config_sha256,
            "preprocessing_profile": self.preprocessing_profile,
            "weighting_policy": self.weighting_policy,
            "resolved_weighting_value": self.resolved_weighting_value,
            "fresh_preprocessing_verified": self.fresh_preprocessing_verified,
            "fresh_estimator_verified": self.fresh_estimator_verified,
            "effective_config_verified": self.effective_config_verified,
            "preprocessing_fit_count": self.preprocessing_fit_count,
            "estimator_fit_count": self.estimator_fit_count,
            "held_out_transform_count": self.held_out_transform_count,
            "held_out_predict_count": self.held_out_predict_count,
            "estimator_predict_discrepancy_count": self.estimator_predict_discrepancy_count,
            "prediction_source": self.prediction_source,
            "prediction_validation_passed": self.prediction_validation_passed,
            "metric_calculation_passed": self.metric_calculation_passed,
            "oof_assignment_verified": self.oof_assignment_verified,
            "fold_record_digest": self.fold_record_digest,
            "evaluation_summary": dict(self.evaluation_summary),
        }


@dataclass(frozen=True)
class ResearchTrainingResult:
    """Atomic Phase 8 result explicitly separating genuine predictive results from simulation-only runs."""

    status: str
    campaign_id: str
    trial_id: str
    model_type: str
    validated_hyperparameters: dict[str, Any]
    validated_config_fingerprint: str
    effective_config_sha256: str
    dataset_provenance: str
    dataset_scope: str
    dataset_canonical_fingerprint: str
    split_fingerprint: str
    cv_protocol_version: str
    training_pipeline_protocol_version: str
    metric_definition_protocol_version: str
    preprocessing_profile: str
    contract_profile_id: str
    decision_threshold: float
    threshold_rule: str
    prediction_source: str
    weighting_policy: str
    resolved_weighting_value: Any
    fold_summaries: tuple[FoldExecutionRecord, ...]
    grouped_cv_aggregation: dict[str, Any]
    pooled_oof_evaluation: dict[str, Any]
    oof_metrics_report: MetricsReport
    fold_summary_contract: FoldSummaryMetrics
    patient_overlap_checked_by_upstream_split: bool
    fit_lifecycle_summary: dict[str, Any]
    duration_seconds: float
    authorization_reference: str
    result_classification: str = RESULT_CLASS_GENUINE_PREDICTIVE
    is_simulation_only: bool = False
    eligible_for_trained_candidate: bool = True
    eligible_for_model_selection: bool = False
    eligible_for_official_evaluation: bool = False
    provenance_mode: str = RESEARCH_PROVENANCE_MODE
    production_lineage_eligible: bool = False
    restricted_runtime_isolation_verified: bool = False
    artifact_published: bool = False
    mlflow_activated: bool = False
    research_limitations: tuple[str, ...] = (
        "Synthetic verification run ONLY; metrics do not establish clinical predictive performance.",
        "LOCAL_SUPERVISED_RESEARCH_ONLY trust model; production_lineage_eligible=False.",
        "Artifacts and MLflow tracking disabled (CandidateResult Phase 10 fields omitted).",
    )

    def __post_init__(self) -> None:
        if (
            self.production_lineage_eligible is not False
            or self.restricted_runtime_isolation_verified is not False
            or self.artifact_published is not False
            or self.mlflow_activated is not False
            or self.eligible_for_model_selection is not False
            or self.eligible_for_official_evaluation is not False
        ):
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Invalid lineage, isolation, selection, or artifact assertion.",
                stage="result_validation",
            )
        if len(self.fold_summaries) != 5 or not self.patient_overlap_checked_by_upstream_split:
            raise TrainingPipelineError(
                TrainingErrorCode.INCOMPLETE_FOLD_EXECUTION,
                "Incomplete fold summaries or unverified split.",
                stage="result_validation",
            )
        sim_flag = bool(self.fit_lifecycle_summary.get("nonfitting_simulation_mode", False))
        est_fits = self.fit_lifecycle_summary.get("estimator_fit_count", 0)
        if self.is_simulation_only or sim_flag or self.result_classification == RESULT_CLASS_SIMULATION_ONLY:
            if (
                not self.is_simulation_only
                or not sim_flag
                or self.result_classification != RESULT_CLASS_SIMULATION_ONLY
                or self.status != "SIMULATION_ONLY"
                or self.eligible_for_trained_candidate is not False
                or est_fits != 0
                or any(f.estimator_fit_count != 0 for f in self.fold_summaries)
            ):
                raise TrainingPipelineError(
                    TrainingErrorCode.INVALID_TRAINING_REQUEST,
                    "Simulation-only result cannot claim SUCCESS, positive fits, or trained-candidate eligibility.",
                    stage="result_validation",
                )
        elif self.result_classification == RESULT_CLASS_GENUINE_PREDICTIVE:
            if (
                self.status != "SUCCESS"
                or self.eligible_for_trained_candidate is not True
                or est_fits != 5
                or any(f.estimator_fit_count != 1 for f in self.fold_summaries)
            ):
                raise TrainingPipelineError(
                    TrainingErrorCode.INVALID_TRAINING_REQUEST,
                    "Genuine predictive result requires SUCCESS status and 5 fitted folds.",
                    stage="result_validation",
                )
        else:
            raise TrainingPipelineError(
                TrainingErrorCode.INVALID_TRAINING_REQUEST,
                "Unsupported result_classification in ResearchTrainingResult.",
                stage="result_validation",
            )

    def to_sanitized_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "result_classification": self.result_classification,
            "is_simulation_only": self.is_simulation_only,
            "eligible_for_trained_candidate": self.eligible_for_trained_candidate,
            "eligible_for_model_selection": self.eligible_for_model_selection,
            "eligible_for_official_evaluation": self.eligible_for_official_evaluation,
            "campaign_id": self.campaign_id,
            "trial_id": self.trial_id,
            "model_type": self.model_type,
            "validated_hyperparameters": dict(self.validated_hyperparameters),
            "validated_config_fingerprint": self.validated_config_fingerprint,
            "effective_config_sha256": self.effective_config_sha256,
            "dataset_provenance": self.dataset_provenance,
            "dataset_scope": self.dataset_scope,
            "dataset_canonical_fingerprint": self.dataset_canonical_fingerprint,
            "split_fingerprint": self.split_fingerprint,
            "cv_protocol_version": self.cv_protocol_version,
            "training_pipeline_protocol_version": self.training_pipeline_protocol_version,
            "metric_definition_protocol_version": self.metric_definition_protocol_version,
            "preprocessing_profile": self.preprocessing_profile,
            "contract_profile_id": self.contract_profile_id,
            "decision_threshold": self.decision_threshold,
            "threshold_rule": self.threshold_rule,
            "prediction_source": self.prediction_source,
            "weighting_policy": self.weighting_policy,
            "resolved_weighting_value": self.resolved_weighting_value,
            "fold_summaries": [f.to_sanitized_dict() for f in self.fold_summaries],
            "grouped_cv_aggregation": dict(self.grouped_cv_aggregation),
            "pooled_oof_evaluation": dict(self.pooled_oof_evaluation),
            "oof_metrics_report": self.oof_metrics_report.model_dump(mode="json"),
            "fold_summary_contract": self.fold_summary_contract.model_dump(mode="json"),
            "patient_overlap_checked_by_upstream_split": self.patient_overlap_checked_by_upstream_split,
            "fit_lifecycle_summary": dict(self.fit_lifecycle_summary),
            "duration_seconds": self.duration_seconds,
            "authorization_reference": self.authorization_reference,
            "provenance_mode": self.provenance_mode,
            "production_lineage_eligible": False,
            "restricted_runtime_isolation_verified": False,
            "artifact_published": False,
            "mlflow_activated": False,
            "research_limitations": list(self.research_limitations),
        }

    @staticmethod
    def build_from_verified_bundle(
        *,
        campaign_id: str,
        trial_id: str,
        model_type: str,
        validated_hyperparameters: dict[str, Any],
        validated_config_fingerprint: str,
        effective_config_sha256: str,
        dataset_provenance: str,
        dataset_scope: str,
        dataset_canonical_fingerprint: str,
        split_fingerprint: str,
        cv_protocol_version: str,
        preprocessing_profile: str,
        contract_profile_id: str,
        weighting_policy: str,
        resolved_weighting_value: Any,
        fold_records: list[FoldExecutionRecord],
        oof_bundle: Any,
        fit_lifecycle_summary: dict[str, Any],
        duration_seconds: float,
        authorization_reference: str,
        is_simulation_only: bool = False,
    ) -> ResearchTrainingResult:
        agg_obj = oof_bundle.grouped_cv_aggregation
        if agg_obj is None or not agg_obj.is_complete_cv_result or not agg_obj.eligible_for_cv_reporting:
            raise TrainingPipelineError(
                TrainingErrorCode.INCOMPLETE_FOLD_EXECUTION,
                "Grouped CV aggregation incomplete or ineligible.",
                stage="result_construction",
            )
        if is_simulation_only:
            status = "SIMULATION_ONLY"
            res_class = RESULT_CLASS_SIMULATION_ONLY
            eligible_candidate = False
            limitations = (
                "NON-FITTING ORCHESTRATION SIMULATION ONLY (0 predictive fits); ineligible as a trained candidate.",
                "Cannot activate Agent optimization, champion selection, or official evaluation.",
                "LOCAL_SUPERVISED_RESEARCH_ONLY trust model; production_lineage_eligible=False.",
            )
        else:
            status = "SUCCESS"
            res_class = RESULT_CLASS_GENUINE_PREDICTIVE
            eligible_candidate = True
            if dataset_provenance == RESEARCH_PROVENANCE_MODE:
                limitations = (
                    "Development CV run ONLY on approved V2 train.csv (simulated_decline_5pct_12m target); does not establish clinical utility or independent validation.",
                    "LOCAL_SUPERVISED_RESEARCH_ONLY trust model; production_lineage_eligible=False.",
                    "Artifacts and MLflow tracking disabled (CandidateResult Phase 10 fields omitted).",
                )
            else:
                limitations = (
                    "Synthetic verification run ONLY; metrics do not establish clinical predictive performance.",
                    "LOCAL_SUPERVISED_RESEARCH_ONLY trust model; production_lineage_eligible=False.",
                    "Artifacts and MLflow tracking disabled (CandidateResult Phase 10 fields omitted).",
                )

        return ResearchTrainingResult(
            status=status,
            result_classification=res_class,
            is_simulation_only=bool(is_simulation_only),
            eligible_for_trained_candidate=eligible_candidate,
            eligible_for_model_selection=False,
            eligible_for_official_evaluation=False,
            campaign_id=campaign_id,
            trial_id=trial_id,
            model_type=model_type,
            validated_hyperparameters=dict(validated_hyperparameters),
            validated_config_fingerprint=validated_config_fingerprint,
            effective_config_sha256=effective_config_sha256,
            dataset_provenance=dataset_provenance,
            dataset_scope=dataset_scope,
            dataset_canonical_fingerprint=dataset_canonical_fingerprint,
            split_fingerprint=split_fingerprint,
            cv_protocol_version=cv_protocol_version,
            training_pipeline_protocol_version=TRAINING_PIPELINE_PROTOCOL_VERSION,
            metric_definition_protocol_version=METRIC_DEFINITION_PROTOCOL_VERSION,
            preprocessing_profile=preprocessing_profile,
            contract_profile_id=contract_profile_id,
            decision_threshold=oof_bundle.pooled_oof_evaluation.decision_threshold,
            threshold_rule=APPROVED_THRESHOLD_RULE,
            prediction_source=oof_bundle.pooled_oof_evaluation.prediction_source,
            weighting_policy=weighting_policy,
            resolved_weighting_value=resolved_weighting_value,
            fold_summaries=tuple(fold_records),
            grouped_cv_aggregation=agg_obj.to_sanitized_dict(),
            pooled_oof_evaluation=oof_bundle.pooled_oof_evaluation.to_sanitized_dict(),
            oof_metrics_report=oof_bundle.pooled_oof_evaluation.to_contracts_proposal_metrics_report(),
            fold_summary_contract=agg_obj.to_contracts_proposal_fold_summary(),
            patient_overlap_checked_by_upstream_split=oof_bundle.patient_overlap_checked_by_upstream_split,
            fit_lifecycle_summary=fit_lifecycle_summary,
            duration_seconds=float(duration_seconds),
            authorization_reference=authorization_reference,
            research_limitations=limitations,
        )


def project_trained_candidate_summary(result: Any) -> dict[str, Any]:
    """Local candidate projection helper rejecting simulation, partial, or non-genuine results (Workstream A16.9)."""
    if not isinstance(result, ResearchTrainingResult):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "Trained candidate projection requires a ResearchTrainingResult instance.",
            stage="result_validation",
        )
    if (
        result.is_simulation_only
        or result.result_classification != RESULT_CLASS_GENUINE_PREDICTIVE
        or result.status != "SUCCESS"
        or result.eligible_for_trained_candidate is not True
        or result.fit_lifecycle_summary.get("nonfitting_simulation_mode", True) is not False
        or result.fit_lifecycle_summary.get("estimator_fit_count", 0) != 5
        or len(result.fold_summaries) != 5
        or any(f.estimator_fit_count != 1 for f in result.fold_summaries)
    ):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "Simulation-only, diagnostic, partial, or unfitted result cannot qualify as a trained candidate.",
            stage="result_validation",
        )
    return {
        "projection_kind": RESULT_CLASS_GENUINE_PREDICTIVE,
        "status": "SUCCESS",
        "eligible_for_trained_candidate": True,
        "eligible_for_model_selection": False,
        "eligible_for_official_evaluation": False,
        "production_lineage_eligible": False,
        "campaign_id": result.campaign_id,
        "trial_id": result.trial_id,
        "model_type": result.model_type,
        "validated_config_fingerprint": result.validated_config_fingerprint,
        "effective_config_sha256": result.effective_config_sha256,
        "oof_metrics_report": result.oof_metrics_report.model_dump(mode="json"),
        "fold_summary_contract": result.fold_summary_contract.model_dump(mode="json"),
    }


def project_diagnostic_simulation_metrics(result: Any) -> dict[str, Any]:
    """Read-only diagnostic projection explicitly marked ineligible for Agent/champion/official use."""
    if not isinstance(result, ResearchTrainingResult):
        raise TrainingPipelineError(
            TrainingErrorCode.INVALID_TRAINING_REQUEST,
            "Diagnostic metric projection requires a ResearchTrainingResult instance.",
            stage="result_validation",
        )
    return {
        "projection_kind": RESULT_CLASS_DIAGNOSTIC_ONLY,
        "source_result_classification": result.result_classification,
        "diagnostic_only": True,
        "is_simulation_only": result.is_simulation_only,
        "eligible_for_trained_candidate": False,
        "eligible_for_model_selection": False,
        "eligible_for_official_evaluation": False,
        "provisional_agent_activation_allowed": False,
        "oof_metrics_report": result.oof_metrics_report.model_dump(mode="json"),
        "fold_summary_contract": result.fold_summary_contract.model_dump(mode="json"),
    }


def describe_candidate_result_phase10_boundary() -> dict[str, Any]:
    """Document exact boundary between ResearchTrainingResult and CandidateResult."""
    return {
        "shared_v4_modified": False,
        "local_result_class": "ml.training_results.ResearchTrainingResult",
        "shared_contract_class": "ml.contracts_proposal.CandidateResult",
        "simulation_results_excluded_from_candidate_projection": True,
        "directly_compatible_sub_objects": [
            "oof_metrics_report -> CandidateResult.development_cv_metrics (EvaluationScope='development_cv_oof', genuine predictive only)",
            "fold_summary_contract -> FoldSummaryMetrics (5-fold population ddof=0 summary, genuine predictive only)",
        ],
        "pending_phase10_fields": [
            "artifact_manifest (requires serialized pipeline.joblib + provenance JSON in Phase 10)",
            "mlflow_run_id (requires MLflow activation, prohibited in Phase 8/M1-A16)",
        ],
    }
