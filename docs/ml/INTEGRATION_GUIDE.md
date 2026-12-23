# Integration Guide (`ml/integration/`)

> **Status:** `PHASE11_LOCAL_IMPLEMENTATION_COMPLETE_SHARED_INTEGRATION_PENDING`
> **Live Cross-Member Integration:** `LIVE_CROSS_MEMBER_INTEGRATION_NOT_AUTHORIZED_NOT_EXECUTED`

`ml/integration/` implements Member 1's local provisional Agent and Judge integration layer without modifying Shared V4, Registry 1.6.0, or external Member 2 / Member 3 repositories (neither of which is present in `E:\CKD_AGENT_LOOP`).

## 1. Adapter Modules

| Module | Key Exports | Responsibility |
|---|---|---|
| `ml/integration/errors.py` | `IntegrationError`, `IntegrationErrorCode` | 21-code sanitized fail-closed error taxonomy (`auto_retry_allowed = False`) |
| `ml/integration/schemas.py` | `AgentTrainingRequestEnvelope`, `PreparedTrainingRequest`, `ControlledArtifactReference`, `MLflowLineageRecord`, `JudgeHandoverPackage`, `IntegrationExecutionResponse` | Strict local boundary schemas; `APPROVED_PRIMARY_MODELS`, `EXCLUDED_BASELINE_MODELS` |
| `ml/integration/authorization.py` | `inspect_genuine_execution_readiness`, `require_genuine_predictive_authorization` | Read-only ledger check and fail-closed authorization gate |
| `ml/integration/training_adapter.py` | `prepare_training_request`, `submit_training_request` | Request validation, baseline/scope rejection, budget/auth gate |
| `ml/integration/result_adapter.py` | `project_genuine_training_result`, `project_historical_phase10_reference` | Strict genuine-only result projection & labeled historical reference projection |
| `ml/integration/artifact_adapter.py` | `load_trusted_phase10_artifact_index`, `resolve_controlled_artifact_reference`, `load_verified_artifact_for_nonfitting_inference` | Controlled manifest-verified artifact resolution and bounded-byte reload |
| `ml/integration/tracking_adapter.py` | `get_mlflow_lineage_record`, `verify_artifact_mlflow_ledger_correspondence` | Read-only MLflow lineage lookup and 18/18 correspondence verification |
| `ml/integration/judge_adapter.py` | `build_judge_handover_package` | Metadata + lineage handover packaging for Member 3 Judge (`JUDGE_HANDOVER_SCHEMA_VERSION`) |

## 2. Structured Error Taxonomy (21 Codes)

`INVALID_REQUEST`, `UNSUPPORTED_CONTRACT_VERSION`, `UNSUPPORTED_MODEL_FAMILY`, `INVALID_HYPERPARAMETERS`, `INVALID_IDENTIFIER`, `AUTHORIZATION_REQUIRED`, `AUTHORIZATION_CLOSED`, `PREDICTIVE_BUDGET_EXHAUSTED`, `DATASET_SCOPE_PROHIBITED`, `UNSUPPORTED_EXECUTION_PURPOSE`, `BASELINE_CANDIDATE_PROHIBITED`, `INVALID_RESULT_PROVENANCE`, `ARTIFACT_NOT_FOUND`, `ARTIFACT_INTEGRITY_MISMATCH`, `ARTIFACT_ROLE_MISMATCH`, `UNTRUSTED_ARTIFACT_SOURCE`, `MLFLOW_LINEAGE_UNAVAILABLE`, `MLFLOW_LINEAGE_MISMATCH`, `SHARED_DECISION_PENDING`, `SHARED_GATE_AUTHORIZATION_MISSING`, `INTERNAL_INTEGRATION_FAILURE`.

Every `IntegrationError` emits a fixed public message keyed by `IntegrationErrorCode`, filters `safe_context` through `_SAFE_CONTEXT_KEYS`, strips newlines/backslashes/`..`, and enforces `auto_retry_allowed = False`.

## 3. Contract Status and Open Decisions

- `ml/contracts_proposal.py` (`2.0.0`) is **`PROPOSAL_ONLY_NOT_TEAM_APPROVED`**.
- **`DEC-14`** (Artifact reference format & ownership) — **`OPEN`**.
- **`DEC-15`** (MLflow lineage contract & tracking URI ownership) — **`OPEN`**.
- Shared V4, Registry 1.6.0, Gate A/B, Package B, Shared V5, and Judge Step 2.6 remain external/pending.
