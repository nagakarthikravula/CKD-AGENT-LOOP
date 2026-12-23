"""Immutable local adapter schemas for Phase 11 Member 1 Agent/Judge integration.

STATUS: LOCAL_PROVISIONAL_REPRESENTATIONS — NOT authoritative shared schemas.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

SUPPORTED_PROVISIONAL_CONTRACT_VERSION = "2.0.0"
APPROVED_PRIMARY_MODELS: tuple[str, ...] = ("logistic_regression", "random_forest", "xgboost")
EXCLUDED_BASELINE_MODELS: frozenset[str] = frozenset({"dummy_prior", "egfr_only_logistic_regression"})
SUPPORTED_EXECUTION_PURPOSES: frozenset[str] = frozenset({"CV_REPRODUCTION", "FULL_DEVELOPMENT_REFIT"})
APPROVED_DEV_DATASET_SCOPE = "RESEARCH_V2_DEVELOPMENT_TRAINING_ONLY"
PROHIBITED_DATASET_SCOPES: frozenset[str] = frozenset(
    {
        "official_validation_holdout",
        "restricted_final_evaluation",
        "optional_targets",
        "ACTUAL_VALIDATION",
        "RESTRICTED_FINAL",
    }
)


@dataclass(frozen=True)
class AgentTrainingRequestEnvelope:
    """Agent-compatible training request input accepted by Member 1 request adapter."""

    schema_version: str
    run_id: str
    experiment_id: str
    campaign_id: str
    trial_id: str
    model_type: str
    hyperparameters: Mapping[str, Any]
    preprocessing_profile: str
    weighting_policy: str
    dataset_scope: str = APPROVED_DEV_DATASET_SCOPE
    execution_purpose: str = "CV_REPRODUCTION"
    authorization_reference: str | None = None
    runtime_n_jobs: int | None = None
    decision_threshold: float = 0.5
    calibration_method: str = "none"
    cv_protocol_version: str = "v2-sgkf5-dev-1.0"
    random_seed: int = 42
    # Explicitly rejected if caller attempts to supply unauthorized overrides
    dataset_path_override: str | None = None
    dataset_fingerprint_override: str | None = None
    custom_estimator: Any = None
    caller_authorized_flag: bool = False
    ledger_path_override: str | None = None


@dataclass(frozen=True)
class PreparedTrainingRequest:
    """Non-executable validated request representation (distinct from executed training result)."""

    status: str
    executable: bool
    schema_version: str
    run_id: str
    experiment_id: str
    campaign_id: str
    trial_id: str
    model_type: str
    validated_hyperparameters: dict[str, Any]
    validated_config_fingerprint: str
    preprocessing_profile: str
    contract_profile_id: str
    weighting_policy: str
    execution_purpose: str
    dataset_scope: str
    authorization_status: str
    authorization_reasons: tuple[str, ...]
    effective_predictive_allowance: int
    runtime_n_jobs: int | None
    decision_threshold: float
    cv_protocol_version: str
    production_lineage_eligible: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "executable": False,
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "experiment_id": self.experiment_id,
            "campaign_id": self.campaign_id,
            "trial_id": self.trial_id,
            "model_type": self.model_type,
            "validated_hyperparameters": dict(self.validated_hyperparameters),
            "validated_config_fingerprint": self.validated_config_fingerprint,
            "preprocessing_profile": self.preprocessing_profile,
            "contract_profile_id": self.contract_profile_id,
            "weighting_policy": self.weighting_policy,
            "execution_purpose": self.execution_purpose,
            "dataset_scope": self.dataset_scope,
            "authorization_status": self.authorization_status,
            "authorization_reasons": list(self.authorization_reasons),
            "effective_predictive_allowance": int(self.effective_predictive_allowance),
            "runtime_n_jobs": self.runtime_n_jobs,
            "decision_threshold": float(self.decision_threshold),
            "cv_protocol_version": self.cv_protocol_version,
            "production_lineage_eligible": False,
        }


@dataclass(frozen=True)
class ControlledArtifactReference:
    """Opaque portable local artifact reference (no unrestricted host filesystem paths; DEC-14 OPEN)."""

    artifact_id: str
    artifact_role: str
    model_type: str
    execution_purpose: str
    fold_id: int | None
    fold_status: str
    manifest_schema_version: str
    manifest_sha256: str
    artifact_sha256: str
    artifact_size_bytes: int
    serialization_format: str
    dataset_canonical_fingerprint: str
    requested_config_fingerprint: str
    effective_config_sha256: str
    preprocessing_protocol_version: str
    reservation_id: str
    mlflow_run_id: str | None
    provenance_mode: str
    artifact_status: str
    verification_status: str
    production_lineage_eligible: bool = False
    dec14_status: str = "OPEN"

    def to_dict(self) -> dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "artifact_role": self.artifact_role,
            "model_type": self.model_type,
            "execution_purpose": self.execution_purpose,
            "fold_id": self.fold_id,
            "fold_status": self.fold_status,
            "manifest_schema_version": self.manifest_schema_version,
            "manifest_sha256": self.manifest_sha256,
            "artifact_sha256": self.artifact_sha256,
            "artifact_size_bytes": int(self.artifact_size_bytes),
            "serialization_format": self.serialization_format,
            "dataset_canonical_fingerprint": self.dataset_canonical_fingerprint,
            "requested_config_fingerprint": self.requested_config_fingerprint,
            "effective_config_sha256": self.effective_config_sha256,
            "preprocessing_protocol_version": self.preprocessing_protocol_version,
            "reservation_id": self.reservation_id,
            "mlflow_run_id": self.mlflow_run_id,
            "provenance_mode": self.provenance_mode,
            "artifact_status": self.artifact_status,
            "verification_status": self.verification_status,
            "production_lineage_eligible": False,
            "dec14_status": self.dec14_status,
        }


@dataclass(frozen=True)
class MLflowLineageRecord:
    """Read-only retrieved local MLflow lineage record (DEC-15 OPEN)."""

    experiment_name: str
    experiment_id: str
    mlflow_run_id: str
    run_name: str
    run_status: str
    run_role: str | None
    parent_run_id: str | None
    campaign_id: str | None
    trial_id: str | None
    local_run_id: str | None
    local_experiment_id: str | None
    model_type: str | None
    execution_purpose: str | None
    fold_id: str | None
    artifact_id: str | None
    artifact_sha256: str | None
    reservation_id: str | None
    dataset_fingerprint: str | None
    production_lineage_eligible: bool = False
    dec15_status: str = "OPEN"

    def to_dict(self) -> dict[str, Any]:
        return {
            "experiment_name": self.experiment_name,
            "experiment_id": self.experiment_id,
            "mlflow_run_id": self.mlflow_run_id,
            "run_name": self.run_name,
            "run_status": self.run_status,
            "run_role": self.run_role,
            "parent_run_id": self.parent_run_id,
            "campaign_id": self.campaign_id,
            "trial_id": self.trial_id,
            "local_run_id": self.local_run_id,
            "local_experiment_id": self.local_experiment_id,
            "model_type": self.model_type,
            "execution_purpose": self.execution_purpose,
            "fold_id": self.fold_id,
            "artifact_id": self.artifact_id,
            "artifact_sha256": self.artifact_sha256,
            "reservation_id": self.reservation_id,
            "dataset_fingerprint": self.dataset_fingerprint,
            "production_lineage_eligible": False,
            "dec15_status": self.dec15_status,
        }


@dataclass(frozen=True)
class JudgeHandoverPackage:
    """Member 3 Judge-compatible metadata handover (NO verdict, NO official evaluation executed)."""

    handover_schema_version: str
    model_type: str
    artifact_reference: ControlledArtifactReference
    mlflow_lineage: MLflowLineageRecord
    feature_schema_identity: str
    target_schema_identity: str
    preprocessing_protocol_version: str
    development_metrics_reference: dict[str, Any]
    development_metrics_provenance: str
    research_limitations: tuple[str, ...]
    m8_64_disposition: str
    independent_evaluation_status: str = "NOT_REQUESTED_NOT_EXECUTED"
    official_validation_owner: str = "MEMBER_3_JUDGE"
    restricted_final_eval_owner: str = "MEMBER_3_JUDGE"
    eligible_for_official_evaluation: bool = False
    production_lineage_eligible: bool = False
    dec14_status: str = "OPEN"
    dec15_status: str = "OPEN"

    def to_dict(self) -> dict[str, Any]:
        return {
            "handover_schema_version": self.handover_schema_version,
            "model_type": self.model_type,
            "artifact_reference": self.artifact_reference.to_dict(),
            "mlflow_lineage": self.mlflow_lineage.to_dict(),
            "feature_schema_identity": self.feature_schema_identity,
            "target_schema_identity": self.target_schema_identity,
            "preprocessing_protocol_version": self.preprocessing_protocol_version,
            "development_metrics_reference": dict(self.development_metrics_reference),
            "development_metrics_provenance": self.development_metrics_provenance,
            "research_limitations": list(self.research_limitations),
            "m8_64_disposition": self.m8_64_disposition,
            "independent_evaluation_status": self.independent_evaluation_status,
            "official_validation_owner": self.official_validation_owner,
            "restricted_final_eval_owner": self.restricted_final_eval_owner,
            "eligible_for_official_evaluation": False,
            "production_lineage_eligible": False,
            "dec14_status": self.dec14_status,
            "dec15_status": self.dec15_status,
        }


@dataclass(frozen=True)
class IntegrationExecutionResponse:
    """Structured sanitized Member 1 response to Member 2."""

    status: str
    prepared_request: dict[str, Any] | None = None
    result_projection: dict[str, Any] | None = None
    artifact_references: list[dict[str, Any]] = field(default_factory=list)
    mlflow_lineage: list[dict[str, Any]] = field(default_factory=list)
    error: dict[str, Any] | None = None
    execution_performed: bool = False
    predictive_fits_performed: int = 0
    retries_executed: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "prepared_request": self.prepared_request,
            "result_projection": self.result_projection,
            "artifact_references": list(self.artifact_references),
            "mlflow_lineage": list(self.mlflow_lineage),
            "error": self.error,
            "execution_performed": bool(self.execution_performed),
            "predictive_fits_performed": int(self.predictive_fits_performed),
            "retries_executed": int(self.retries_executed),
        }
