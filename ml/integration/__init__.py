"""Member 1 Phase 11 local Agent/Judge integration interfaces (M1-A23, non-fitting).

STATUS: LOCAL_PROVISIONAL_INTEGRATION_LAYER — Shared V4 / Registry 1.6.0 untouched;
DEC-14 and DEC-15 remain OPEN; predictive execution & actual dataset access NOT AUTHORIZED.
"""

from ml.integration.artifact_adapter import (
    load_trusted_phase10_artifact_index,
    load_verified_artifact_for_nonfitting_inference,
    resolve_controlled_artifact_reference,
)
from ml.integration.authorization import (
    PHASE11_NONFITTING_AUTH_REFERENCE,
    inspect_genuine_execution_readiness,
    require_genuine_predictive_authorization,
)
from ml.integration.errors import IntegrationError, IntegrationErrorCode
from ml.integration.judge_adapter import JUDGE_HANDOVER_SCHEMA_VERSION, build_judge_handover_package
from ml.integration.result_adapter import (
    HISTORICAL_REFERENCE_CLASSIFICATION,
    project_genuine_training_result,
    project_historical_phase10_reference,
)
from ml.integration.schemas import (
    APPROVED_DEV_DATASET_SCOPE,
    APPROVED_PRIMARY_MODELS,
    EXCLUDED_BASELINE_MODELS,
    AgentTrainingRequestEnvelope,
    ControlledArtifactReference,
    IntegrationExecutionResponse,
    JudgeHandoverPackage,
    MLflowLineageRecord,
    PreparedTrainingRequest,
)
from ml.integration.tracking_adapter import (
    EXPECTED_PHASE10_EXPERIMENT_ID,
    get_mlflow_lineage_record,
    verify_artifact_mlflow_ledger_correspondence,
)
from ml.integration.training_adapter import prepare_training_request, submit_training_request

__all__ = [
    "APPROVED_DEV_DATASET_SCOPE",
    "APPROVED_PRIMARY_MODELS",
    "EXCLUDED_BASELINE_MODELS",
    "EXPECTED_PHASE10_EXPERIMENT_ID",
    "HISTORICAL_REFERENCE_CLASSIFICATION",
    "JUDGE_HANDOVER_SCHEMA_VERSION",
    "PHASE11_NONFITTING_AUTH_REFERENCE",
    "AgentTrainingRequestEnvelope",
    "ControlledArtifactReference",
    "IntegrationError",
    "IntegrationErrorCode",
    "IntegrationExecutionResponse",
    "JudgeHandoverPackage",
    "MLflowLineageRecord",
    "PreparedTrainingRequest",
    "build_judge_handover_package",
    "get_mlflow_lineage_record",
    "inspect_genuine_execution_readiness",
    "load_trusted_phase10_artifact_index",
    "load_verified_artifact_for_nonfitting_inference",
    "prepare_training_request",
    "project_genuine_training_result",
    "project_historical_phase10_reference",
    "require_genuine_predictive_authorization",
    "resolve_controlled_artifact_reference",
    "submit_training_request",
    "verify_artifact_mlflow_ledger_correspondence",
]
