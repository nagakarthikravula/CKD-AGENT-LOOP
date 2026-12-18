# Phase 5 Controller Hardening (`M2-FND-001` through `M2-FND-003`)

Part A of Phase 5 resolved three defects identified against the Phase 4 Agent Foundation vertical slice (`M2_Agent_Foundation_V1`).

## M2-FND-001 — Independent Synthetic Runtime Facts (No Circular Validation)
- **Defect**: `AgentController.run_single_candidate()` derived `expected_dev_patient_count` from `result.cv_metrics.fold_metrics[0].total_patients` returned by the Trainer itself.
- **Correction**: Added immutable `SyntheticRuntimeFacts` (`agent/mock_contracts.py`) carrying independent `dataset_fingerprint`, `split_manifest_id`, `expected_dev_patient_count`, `expected_dev_sample_count`, `evaluation_protocol_version`, `training_protocol_version`, `runtime_n_jobs`, `max_active_attempt`, `require_defined_auroc`, and `require_complete_search_space`. `AgentController.__init__` accepts `runtime_facts: SyntheticRuntimeFacts | None = None` (defaulting to canonical synthetic facts aligned with `AgentConfig`) and validates both `dataset_fingerprint` / `split_manifest_id` and `total_patients` / `total_oof_samples` strictly against those independent facts.
- **Verification**: `test_controller_m2_fnd_001_rejects_candidate_contradicting_independent_runtime_facts` confirms an internally consistent Trainer double reporting `300` patients / `600` samples is rejected cleanly.

## M2-FND-002 — Provenance Provider Exception & Tampering Boundary
- **Defect**: Mock provenance retrieval (`provenance_provider.get_last_provenance(...)`) lacked a protective boundary against provider exceptions, wrong return types, or tampered synthetic provenance hashes.
- **Correction**: Wrapped provenance retrieval, type verification (`isinstance(..., ArtifactProvenance)`), `revalidate_artifact_provenance()`, canonical synthetic hash comparison (`validate_artifact_provenance_sha256` when supplied), and `validate_production_candidate_acceptance()` inside a `try/except` boundary in `agent/controller.py` that blocks Judge invocation, sanitizes errors via `sanitize_exception_message()`, and returns `EXECUTION_REJECTED` cleanly.
- **Verification**: `test_controller_m2_fnd_002_provenance_provider_exceptions_and_tampering_safe`.

## M2-FND-003 — Safe Invalid-Request Error Construction
- **Defect**: Malformed or tampered `ExperimentRequest` fields (`campaign_id`, `experiment_id`, `attempt`, invalid object type) risked secondary Pydantic validation exceptions while constructing `MockExecutionResult`.
- **Correction**: Updated `MockExecutionResult` (`agent/mock_contracts.py`) with `validated_identity: StrictBool = True` and nullable `campaign_id`, `experiment_id`, `attempt`. Both `AgentController` and `PersistentAgentController` pre-validate each identity scalar independently before constructing error results: valid scalars are preserved, unsafe/invalid identifiers remain `None` with `validated_identity=False`, budget is not reserved, and neither Trainer nor Judge is invoked.
- **Verification**: `test_controller_m2_fnd_003_invalid_request_safe_error_construction` and `test_persistent_controller_invalid_request_and_persistence_failure_blocks_safely`.
