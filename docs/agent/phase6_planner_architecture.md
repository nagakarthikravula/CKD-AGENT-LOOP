# Phase 6 Experiment Planner Architecture

## 1. Modules
- `agent/search_space.py`: Authoritative V4 active search space metadata, fixed-setting exclusions, conditional Optuna parameter names, and startup configs.
- `agent/planner_models.py`: Strict Pydantic models (`ExperimentProposal`, `ProposalSource`, `ProposalReasonCode`).
- `agent/planner.py`: `ExperimentPlanner`, `make_baseline_experiment_id()`, `make_optuna_experiment_id()`.
- `agent/tools.py`: `AgentInternalTools` internal Python typed operations.

## 2. Responsibilities & Invariants
- `ExperimentPlanner` constructs V4-compliant `ExperimentRequest` instances strictly bound to:
  - Immutable `AgentConfig` scientific settings (`schema_version = "1.0.0"`, `dataset_version = "V2"`, `feature_schema_version = "2.0"`, `feature_bundle = "full_v2"`, `preprocessing_profile = "default_v2"`, `evaluation_protocol_version = "v2-sgkf5-dev-1.0"`, `training_protocol_version = "v2-train-pipeline-1.0"`, `random_seed = 42`, `cv_folds = 5`, `calibration_method = "none"`, `decision_threshold = 0.5`).
  - Trusted `SyntheticRuntimeFacts` (`dataset_fingerprint`, `split_manifest_id`; explicitly synthetic, never claimed as actual CKD V2 digests).
  - Authoritative active domain validator (`shared.hyperparameters.validate_initial_agent_search_parameters`).
  - Phase 5 `CampaignRegistry` recovery assessment and budget snapshot.
- **Deterministic Lowercase Portable IDs**:
  - Baseline: `exp-baseline-dummy-001` (`category = BASELINE`, `optuna_trial_number = None`, outside Optuna).
  - Optimized Optuna trials: `exp-opt-{lr|rf|xgb}-t{trial:04d}` (`category = OPTIMIZED`, `attempt = 1`).
  - Authorized retries (`attempt = 2`) reuse exact `experiment_id`, `optuna_trial_number`, `model_type`, canonical `hyperparameters`, and `experiment_signature`.
- `ProposalReasonCode` and `rationale` capture deterministic planner/sampler rules only (no synthetic LLM reasoning).
