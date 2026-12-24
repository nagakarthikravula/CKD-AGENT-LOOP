"""Sanitized structured error taxonomy for Member 1 local Phase 11 integration adapters.

STATUS: LOCAL_PROVISIONAL_ONLY — does not modify Shared V4 or Registry 1.6.0.
Current retry policy: zero automatic retries (retryable metadata never triggers a retry).
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import Enum
from typing import Any


class IntegrationErrorCode(str, Enum):
    INVALID_REQUEST = "INVALID_REQUEST"
    UNSUPPORTED_CONTRACT_VERSION = "UNSUPPORTED_CONTRACT_VERSION"
    UNSUPPORTED_MODEL_FAMILY = "UNSUPPORTED_MODEL_FAMILY"
    INVALID_HYPERPARAMETERS = "INVALID_HYPERPARAMETERS"
    INVALID_IDENTIFIER = "INVALID_IDENTIFIER"
    AUTHORIZATION_REQUIRED = "AUTHORIZATION_REQUIRED"
    AUTHORIZATION_CLOSED = "AUTHORIZATION_CLOSED"
    PREDICTIVE_BUDGET_EXHAUSTED = "PREDICTIVE_BUDGET_EXHAUSTED"
    DATASET_SCOPE_PROHIBITED = "DATASET_SCOPE_PROHIBITED"
    UNSUPPORTED_EXECUTION_PURPOSE = "UNSUPPORTED_EXECUTION_PURPOSE"
    BASELINE_CANDIDATE_PROHIBITED = "BASELINE_CANDIDATE_PROHIBITED"
    INVALID_RESULT_PROVENANCE = "INVALID_RESULT_PROVENANCE"
    ARTIFACT_NOT_FOUND = "ARTIFACT_NOT_FOUND"
    ARTIFACT_INTEGRITY_MISMATCH = "ARTIFACT_INTEGRITY_MISMATCH"
    ARTIFACT_ROLE_MISMATCH = "ARTIFACT_ROLE_MISMATCH"
    UNTRUSTED_ARTIFACT_SOURCE = "UNTRUSTED_ARTIFACT_SOURCE"
    MLFLOW_LINEAGE_UNAVAILABLE = "MLFLOW_LINEAGE_UNAVAILABLE"
    MLFLOW_LINEAGE_MISMATCH = "MLFLOW_LINEAGE_MISMATCH"
    SHARED_DECISION_PENDING = "SHARED_DECISION_PENDING"
    SHARED_GATE_AUTHORIZATION_MISSING = "SHARED_GATE_AUTHORIZATION_MISSING"
    INTERNAL_INTEGRATION_FAILURE = "INTERNAL_INTEGRATION_FAILURE"


_PUBLIC_MESSAGES: dict[IntegrationErrorCode, str] = {
    IntegrationErrorCode.INVALID_REQUEST: "The integration request failed structural validation.",
    IntegrationErrorCode.UNSUPPORTED_CONTRACT_VERSION: "The requested contract schema version is not supported.",
    IntegrationErrorCode.UNSUPPORTED_MODEL_FAMILY: "The requested model family is not supported.",
    IntegrationErrorCode.INVALID_HYPERPARAMETERS: "One or more hyperparameters failed active domain validation.",
    IntegrationErrorCode.INVALID_IDENTIFIER: "One or more identifiers failed strict safety validation.",
    IntegrationErrorCode.AUTHORIZATION_REQUIRED: "Explicit active execution authorization is required.",
    IntegrationErrorCode.AUTHORIZATION_CLOSED: "Genuine predictive authorization is closed.",
    IntegrationErrorCode.PREDICTIVE_BUDGET_EXHAUSTED: "No genuine predictive fitting allowance remains.",
    IntegrationErrorCode.DATASET_SCOPE_PROHIBITED: "The requested dataset scope is prohibited under active policy.",
    IntegrationErrorCode.UNSUPPORTED_EXECUTION_PURPOSE: "The requested execution purpose is not supported.",
    IntegrationErrorCode.BASELINE_CANDIDATE_PROHIBITED: "Scientific baseline models cannot qualify as optimization candidates.",
    IntegrationErrorCode.INVALID_RESULT_PROVENANCE: "Result provenance is invalid or ineligible for requested projection.",
    IntegrationErrorCode.ARTIFACT_NOT_FOUND: "The requested artifact identity was not found in the trusted local index.",
    IntegrationErrorCode.ARTIFACT_INTEGRITY_MISMATCH: "Artifact checksum, size, or manifest integrity verification failed.",
    IntegrationErrorCode.ARTIFACT_ROLE_MISMATCH: "Artifact role does not match the requested operation or execution purpose.",
    IntegrationErrorCode.UNTRUSTED_ARTIFACT_SOURCE: "Artifact path or source is untrusted or escapes the approved local root.",
    IntegrationErrorCode.MLFLOW_LINEAGE_UNAVAILABLE: "The requested local MLflow lineage record is unavailable.",
    IntegrationErrorCode.MLFLOW_LINEAGE_MISMATCH: "MLflow run metadata disagrees with artifact or ledger lineage.",
    IntegrationErrorCode.SHARED_DECISION_PENDING: "Operation requires resolution of an open shared decision.",
    IntegrationErrorCode.SHARED_GATE_AUTHORIZATION_MISSING: "Operation requires outstanding shared gate authorization.",
    IntegrationErrorCode.INTERNAL_INTEGRATION_FAILURE: "An internal integration failure occurred.",
}

_SAFE_CONTEXT_KEYS: frozenset[str] = frozenset(
    {
        "model_type",
        "execution_purpose",
        "artifact_id",
        "fold_id",
        "run_id",
        "experiment_id",
        "campaign_id",
        "trial_id",
        "decision_id",
        "budget_used",
        "budget_limit",
        "stage",
        "schema_version",
    }
)


def _sanitize_context(ctx: Mapping[str, Any] | None) -> dict[str, Any]:
    if not isinstance(ctx, Mapping):
        return {}
    out: dict[str, Any] = {}
    for k, v in ctx.items():
        if k not in _SAFE_CONTEXT_KEYS:
            continue
        if isinstance(v, (bool, int)) and not isinstance(v, bool):
            out[k] = int(v)
        elif isinstance(v, str) and len(v) <= 128 and not any(ch in v for ch in ("\n", "\r", "\x00", "\\", "..")):
            out[k] = v
    return out


class IntegrationError(RuntimeError):
    """Sanitized fail-closed error propagated across Member 1 integration boundaries."""

    def __init__(
        self,
        code: IntegrationErrorCode,
        *,
        stage: str = "integration",
        retryable: bool = False,
        execution_identity: str | None = None,
        safe_context: Mapping[str, Any] | None = None,
        internal_diagnostic: str = "",
    ) -> None:
        self.code = code
        self.public_message = _PUBLIC_MESSAGES[code]
        self.stage = str(stage) if isinstance(stage, str) and len(stage) <= 64 else "integration"
        self.retryable = bool(retryable)
        self.auto_retry_allowed = False  # Hard Phase 11 policy: 0 automatic retries
        self.execution_identity = (
            execution_identity
            if (isinstance(execution_identity, str) and len(execution_identity) <= 128 and ".." not in execution_identity and "\\" not in execution_identity)
            else None
        )
        self.safe_context = _sanitize_context(safe_context)
        self._internal_diagnostic = str(internal_diagnostic)
        super().__init__(f"[{code.value}] {self.public_message}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_code": self.code.value,
            "message": self.public_message,
            "stage": self.stage,
            "retryable": self.retryable,
            "auto_retry_allowed": False,
            "execution_identity": self.execution_identity,
            "safe_context": dict(self.safe_context),
        }
