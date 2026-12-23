"""Member 1 training request adapter, non-executing preparation, and closed-budget execution guard.

Wraps `ml.training_pipeline.run_research_training` without modifying or bypassing it.
Under Phase 11 (M1-A23), predictive execution and actual dataset access are NOT AUTHORIZED:
- `prepare_training_request()` returns a non-executable `PreparedTrainingRequest` (0 fits, 0 dataset access).
- `submit_training_request()` ALWAYS denies real predictive execution while ledger is CLOSED / remaining == 0.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ml.integration.authorization import (
    inspect_genuine_execution_readiness,
    require_genuine_predictive_authorization,
)
from ml.integration.errors import IntegrationError, IntegrationErrorCode
from ml.integration.schemas import (
    APPROVED_DEV_DATASET_SCOPE,
    APPROVED_PRIMARY_MODELS,
    EXCLUDED_BASELINE_MODELS,
    PROHIBITED_DATASET_SCOPES,
    SUPPORTED_EXECUTION_PURPOSES,
    SUPPORTED_PROVISIONAL_CONTRACT_VERSION,
    AgentTrainingRequestEnvelope,
    IntegrationExecutionResponse,
    PreparedTrainingRequest,
)
from ml.model_configuration import ModelConfigurationError, validate_model_configuration
from ml.model_weighting import resolve_model_weighting, validate_active_development_weighting
from ml.preprocessing import PreprocessingProfile
from ml.training_accounting import DEFAULT_ASSIGNMENT_LEDGER_PATH

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,127}$")
_WIN_RESERVED = frozenset({"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)})

_CONTRACT_PROFILE_TO_INTERNAL: dict[str, PreprocessingProfile] = {
    "linear_scaled_median_indicator_onehot": PreprocessingProfile.SCALED_LINEAR,
    "tree_median_indicator_onehot": PreprocessingProfile.UNSCALED_TREE,
    "SCALED_LINEAR": PreprocessingProfile.SCALED_LINEAR,
    "UNSCALED_TREE": PreprocessingProfile.UNSCALED_TREE,
}


def _check_safe_id(value: Any, field_name: str) -> str:
    if (
        not isinstance(value, str)
        or not _SAFE_ID_RE.fullmatch(value)
        or ".." in value
        or value.endswith(".")
        or value.upper().split(".")[0] in _WIN_RESERVED
    ):
        raise IntegrationError(
            IntegrationErrorCode.INVALID_IDENTIFIER,
            stage="request_validation",
            safe_context={"stage": field_name},
        )
    return value


def prepare_training_request(
    envelope: AgentTrainingRequestEnvelope,
    *,
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
) -> PreparedTrainingRequest:
    """Validate and normalize an Agent-compatible request WITHOUT dataset access, fitting, or MLflow writes."""
    if not isinstance(envelope, AgentTrainingRequestEnvelope):
        raise IntegrationError(IntegrationErrorCode.INVALID_REQUEST, stage="request_validation")

    if envelope.schema_version != SUPPORTED_PROVISIONAL_CONTRACT_VERSION:
        raise IntegrationError(
            IntegrationErrorCode.UNSUPPORTED_CONTRACT_VERSION,
            stage="request_validation",
            safe_context={"schema_version": str(envelope.schema_version)[:32]},
        )

    run_id = _check_safe_id(envelope.run_id, "run_id")
    experiment_id = _check_safe_id(envelope.experiment_id, "experiment_id")
    campaign_id = _check_safe_id(envelope.campaign_id, "campaign_id")
    trial_id = _check_safe_id(envelope.trial_id, "trial_id")

    # Reject caller-supplied overrides & injected estimators
    if (
        envelope.dataset_path_override is not None
        or envelope.dataset_fingerprint_override is not None
        or envelope.custom_estimator is not None
    ):
        raise IntegrationError(
            IntegrationErrorCode.INVALID_REQUEST,
            stage="request_validation",
            execution_identity=f"{campaign_id}__{trial_id}",
            internal_diagnostic="Caller overrides (dataset_path/fingerprint/custom_estimator) are prohibited.",
        )

    if envelope.dataset_scope in PROHIBITED_DATASET_SCOPES or envelope.dataset_scope != APPROVED_DEV_DATASET_SCOPE:
        raise IntegrationError(
            IntegrationErrorCode.DATASET_SCOPE_PROHIBITED,
            stage="request_validation",
            execution_identity=f"{campaign_id}__{trial_id}",
        )

    if envelope.execution_purpose not in SUPPORTED_EXECUTION_PURPOSES:
        raise IntegrationError(
            IntegrationErrorCode.UNSUPPORTED_EXECUTION_PURPOSE,
            stage="request_validation",
            execution_identity=f"{campaign_id}__{trial_id}",
            safe_context={"execution_purpose": str(envelope.execution_purpose)[:64]},
        )

    if envelope.model_type in EXCLUDED_BASELINE_MODELS:
        raise IntegrationError(
            IntegrationErrorCode.BASELINE_CANDIDATE_PROHIBITED,
            stage="request_validation",
            execution_identity=f"{campaign_id}__{trial_id}",
            safe_context={"model_type": envelope.model_type},
        )
    if envelope.model_type not in APPROVED_PRIMARY_MODELS:
        raise IntegrationError(
            IntegrationErrorCode.UNSUPPORTED_MODEL_FAMILY,
            stage="request_validation",
            execution_identity=f"{campaign_id}__{trial_id}",
            safe_context={"model_type": str(envelope.model_type)[:64]},
        )

    if envelope.preprocessing_profile not in _CONTRACT_PROFILE_TO_INTERNAL:
        raise IntegrationError(
            IntegrationErrorCode.INVALID_HYPERPARAMETERS,
            stage="configuration_validation",
            execution_identity=f"{campaign_id}__{trial_id}",
            safe_context={"model_type": envelope.model_type},
            internal_diagnostic="Unsupported preprocessing_profile.",
        )
    internal_prep = _CONTRACT_PROFILE_TO_INTERNAL[envelope.preprocessing_profile]

    if envelope.calibration_method != "none":
        raise IntegrationError(
            IntegrationErrorCode.INVALID_HYPERPARAMETERS,
            stage="configuration_validation",
            execution_identity=f"{campaign_id}__{trial_id}",
            internal_diagnostic="Calibration fitting is disabled.",
        )
    if envelope.cv_protocol_version != "v2-sgkf5-dev-1.0":
        raise IntegrationError(
            IntegrationErrorCode.INVALID_REQUEST,
            stage="configuration_validation",
            execution_identity=f"{campaign_id}__{trial_id}",
        )

    try:
        vcfg = validate_model_configuration(
            envelope.model_type,
            dict(envelope.hyperparameters),
            weighting_policy=envelope.weighting_policy,
            runtime_n_jobs=envelope.runtime_n_jobs,
            requested_preprocessing_profile=internal_prep,
        )
        scale_choice = vcfg.validated_hyperparameters.get("scale_pos_weight") if envelope.model_type == "xgboost" else None
        w_res = resolve_model_weighting(
            envelope.model_type,
            policy=vcfg.requested_weighting_policy,
            scale_pos_weight_choice=scale_choice if vcfg.requested_weighting_policy != "training_fold_ratio" else None,
        )
        validate_active_development_weighting(envelope.model_type, w_res)
    except ModelConfigurationError as exc:
        raise IntegrationError(
            IntegrationErrorCode.INVALID_HYPERPARAMETERS,
            stage="configuration_validation",
            execution_identity=f"{campaign_id}__{trial_id}",
            safe_context={"model_type": envelope.model_type},
            internal_diagnostic=str(exc),
        ) from None

    auth_diag = inspect_genuine_execution_readiness(
        authorization_reference=envelope.authorization_reference,
        ledger_path=ledger_path,
        caller_authorized_flag=envelope.caller_authorized_flag,
        ledger_path_override=envelope.ledger_path_override,
    )

    return PreparedTrainingRequest(
        status="REQUEST_VALIDATED_EXECUTION_NOT_AUTHORIZED",
        executable=False,
        schema_version=envelope.schema_version,
        run_id=run_id,
        experiment_id=experiment_id,
        campaign_id=campaign_id,
        trial_id=trial_id,
        model_type=envelope.model_type,
        validated_hyperparameters=dict(vcfg.validated_hyperparameters),
        validated_config_fingerprint=vcfg.config_fingerprint,
        preprocessing_profile=vcfg.preprocessing_profile.value,
        contract_profile_id=vcfg.contract_profile_id,
        weighting_policy=vcfg.requested_weighting_policy,
        execution_purpose=envelope.execution_purpose,
        dataset_scope=envelope.dataset_scope,
        authorization_status="NOT_AUTHORIZED",
        authorization_reasons=tuple(auth_diag["reasons"]),
        effective_predictive_allowance=int(auth_diag["effective_predictive_allowance"]),
        runtime_n_jobs=vcfg.runtime_n_jobs,
        decision_threshold=float(envelope.decision_threshold),
        cv_protocol_version=envelope.cv_protocol_version,
        production_lineage_eligible=False,
    )


def submit_training_request(
    envelope: AgentTrainingRequestEnvelope,
    *,
    ledger_path: Path = DEFAULT_ASSIGNMENT_LEDGER_PATH,
) -> IntegrationExecutionResponse:
    """Agent-facing submission entry point: validates request, checks live auth/budget, denies while CLOSED."""
    try:
        prepared = prepare_training_request(envelope, ledger_path=ledger_path)
        require_genuine_predictive_authorization(
            authorization_reference=envelope.authorization_reference,
            ledger_path=ledger_path,
            caller_authorized_flag=envelope.caller_authorized_flag,
            ledger_path_override=envelope.ledger_path_override,
            execution_identity=f"{prepared.campaign_id}__{prepared.trial_id}",
        )
        # Unreachable under Phase 11 closed-budget authorization
        raise IntegrationError(IntegrationErrorCode.AUTHORIZATION_CLOSED, stage="authorization")
    except IntegrationError as exc:
        return IntegrationExecutionResponse(
            status="DENIED",
            prepared_request=None,
            result_projection=None,
            error=exc.to_dict(),
            execution_performed=False,
            predictive_fits_performed=0,
            retries_executed=0,
        )
