# Agent Configuration Reference (`configs/agent_config.yaml`)

Loaded explicitly via `load_agent_config(path: Path) -> AgentConfig` (zero import-time configuration loading). Duplicate YAML keys, unknown fields, `NaN`/`Inf`, boolean coercion on integer fields, and non-mapping roots are rejected via `AgentConfigurationError`.

---

## Sections & Enforced vs. Declared Policies

| Section | Key Fields | Enforcement Status in Phase 3–4 |
|---|---|---|
| **`project`** | `project_id` (`validate_identifier`), `config_version="1.0.0"`, `execution_mode` (`"mock"` \| `"production"`) | **Operationally enforced**: `"production"` fails closed with `ProductionModeUnsupportedError`. |
| **`dataset_and_evaluation`** | `dataset_version="V2"`, `feature_schema_version="2.0"`, `feature_bundle="full_v2"`, `preprocessing_profile="default_v2"`, `evaluation_protocol_version="v2-sgkf5-dev-1.0"`, `training_protocol_version="v2-train-pipeline-1.0"`, `random_seed=42`, `cv_folds=5`, `calibration_method="none"`, `decision_threshold=0.5` | **Operationally enforced** across `AgentConfig`, `AgentController`, and `shared` V4 schemas. |
| **`optimization`** | `objective="cv_metrics.auroc"`, `direction="maximize"`, `sampler="tpe"`, `sampler_seed=42`, `startup_trials=5`, `sequential_only=true`, `supported_optimization_models=["logistic_regression","random_forest","xgboost"]` | Config validated; Optuna TPE loop **not operational until Phase 7**. |
| **`execution_budget`** | `dummy_baseline_runs=1`, `max_optimized_logical_experiments=12`, `max_additional_retries=2`, `max_total_trainer_invocations=15`, `max_attempts_per_logical_experiment=2`, `max_consecutive_failed_logical_experiments=3`, `max_duplicate_proposals=20` | Consistency & `<= 2` attempt cap validated on load; durable accounting/duplicate blocking **deferred to Phase 5**. |
| **`resource_policy`** | `provisional_campaign_duration_minutes=90`, `provisional_per_training_duration_minutes=10`, `runtime_n_jobs=2` | `runtime_n_jobs` enforced in mock acceptance; duration limits are **declared provisional policy only (not OS hard timeouts)**. |
| **`tracking`** | `mlflow_experiment_name="CKD_AGENT_LOOP_V2"`, `enabled=false` | Tracking isolated/disabled for Phase 3–4; MLflow integration **deferred to Phase 12**. |
| **`judge`** | `mode="mock_only"`, `production_judge_available=false`, `final_evaluation_enabled=false`, `production_acceptance_thresholds_defined=false` | Enforces mock-only isolation and forbids enabling final evaluation via config. |
