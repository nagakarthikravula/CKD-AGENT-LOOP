# Original Phase 2.1 Regression Coverage Disposition (All 120 Test Items)

This document explicitly maps all **120 test items** from Member 1's preserved baseline (`tests/test_phase2_contracts.py` against `ml/contracts_proposal.py` `2.0.0`) to Member 2's authoritative shared contract suite (`tests/shared/` against `shared/` `1.0.0`).

> **Scope Honesty Note**: Passing the original 120-test suite in the isolated handover directory proves the preserved provisional source remains intact; it is **not** claimed as migration proof. Each item below has an explicit disposition in the authoritative `shared/` suite.

---

## 1. Item-by-Item Disposition Matrix (120 / 120 Items)

| Original Test (`tests/test_phase2_contracts.py`) | Items | Disposition Category | Authoritative `tests/shared/` Coverage & Notes |
|---|---:|---|---|
| `test_01_valid_experiment_request` | 1 | **Migrated shared-contract coverage** | `test_experiment_request.py::test_valid_experiment_request_and_identities` (updated to `1.0.0`, `campaign_id`, `attempt`, `split_manifest_id`, `feature_bundle`, `default_v2`) |
| `test_02_missing_required_request_field` | 1 | **Migrated shared-contract coverage** | `test_experiment_request.py::test_missing_required_fields_rejected` |
| `test_03_unsupported_schema_version` | 1 | **Migrated shared-contract coverage** | `test_experiment_request.py::test_invalid_scalar_versions_and_fixed_settings_rejected` |
| `test_04_unsupported_model_type` | 1 | **Migrated shared-contract coverage** | `test_hyperparameters.py::test_invalid_agent_parameters[unknown-hp0]` |
| `test_05_invalid_hyperparameter_type_and_domain` | 6 | **Migrated shared-contract coverage** | `test_hyperparameters.py::test_invalid_agent_parameters`, `test_expression_text_rejected`, `test_experiment_request.py::test_invalid_or_protected_agent_hyperparameters_rejected` |
| `test_06_invalid_random_seed` | 5 | **Intentional architectural replacement** + **Migrated** | `ExperimentRequest` now enforces fixed `random_seed=42` (`test_experiment_request.py::test_invalid_scalar_versions_and_fixed_settings_rejected`); bool/float/str/non-42 rejected |
| `test_07_invalid_cv_fold_count` | 5 | **Intentional architectural replacement** + **Migrated** | `ExperimentRequest` now enforces fixed `cv_folds=5` (`test_experiment_request.py::test_invalid_scalar_versions_and_fixed_settings_rejected`); bool/float/non-5 rejected |
| `test_08_invalid_decision_threshold` | 6 | **Intentional architectural replacement** + **Migrated** | `ExperimentRequest` enforces fixed `decision_threshold=0.5`; `MetricsReport` enforces `(0.0, 1.0)` finite (`test_metrics.py::test_metric_bounds_finiteness_and_strict_types`) |
| `test_09_unexpected_request_fields` | 1 | **Migrated shared-contract coverage** | `test_experiment_request.py::test_extra_fields_and_forbidden_aliases_rejected` |
| `test_10_invalid_experiment_identifier` | 8 | **Migrated shared-contract coverage** | `test_validators.py::test_invalid_identifier`, `test_experiment_request.py::test_unsafe_identifiers_rejected_across_id_fields` |
| `test_11a_path_traversal_in_artifact_and_experiment_identifiers` | 5 | **Migrated shared-contract coverage** | `test_validators.py::test_invalid_identifier`, `test_experiment_request.py::test_unsafe_identifiers_rejected_across_id_fields` |
| `test_11b_path_traversal_and_host_paths_in_artifact_uri` | 10 | **Migrated shared-contract coverage** + **URI format replacement** | `test_validators.py::test_invalid_artifact_uri`, `test_artifacts.py::test_noncanonical_and_unsafe_uris_rejected` (canonical `<campaign_id>/<experiment_id>/attempt_NNN/...` without `artifacts/` prefix) |
| `test_12_valid_metrics_report` | 1 | **Migrated shared-contract coverage** | `test_metrics.py::test_valid_metrics_report_full_precision` |
| `test_13_out_of_range_probability_based_metric` | 4 | **Migrated shared-contract coverage** | `test_metrics.py::test_metric_bounds_finiteness_and_strict_types` |
| `test_14_nan_metric_rejection` | 1 | **Migrated shared-contract coverage** | `test_metrics.py::test_metric_bounds_finiteness_and_strict_types` |
| `test_15_infinity_metric_rejection` | 2 | **Migrated shared-contract coverage** | `test_metrics.py::test_metric_bounds_finiteness_and_strict_types` |
| `test_16_undefined_metric_with_and_without_reason` | 1 | **Migrated shared-contract coverage** | `test_metrics.py::test_zero_denominator_precision_undefined_handling`, `test_no_undefined_reasons_for_defined_metrics_and_no_unknown_keys` |
| `test_17_invalid_confusion_matrix` | 1 | **Migrated shared-contract coverage** | `test_metrics.py::test_confusion_matrix_counts_and_class_consistency` |
| `test_18_confusion_matrix_sample_count_inconsistency` | 1 | **Migrated shared-contract coverage** | `test_metrics.py::test_confusion_matrix_counts_and_class_consistency` |
| `test_19_valid_artifact_manifest` | 1 | **Migrated shared-contract coverage** | `test_artifacts.py::test_valid_artifact_manifest_and_provenance` (manifest + provenance split per v1.0.0) |
| `test_20_invalid_sha256_checksum` | 5 | **Migrated shared-contract coverage** | `test_validators.py::test_invalid_sha256`, `test_experiment_request.py::test_malformed_sha256_rejected` |
| `test_21_missing_artifact_provenance` | 1 | **Migrated shared-contract coverage** | `test_artifacts.py::test_provenance_missing_dependency_or_bad_timestamp_or_git_commit`, `test_unauthorized_features_rejected_in_provenance` |
| `test_22_valid_successful_candidate_result` | 1 | **Migrated shared-contract coverage** | `test_candidate_result.py::test_valid_success_and_failed_candidate_results` |
| `test_23_successful_result_missing_mandatory_artifact_evidence` | 1 | **Migrated shared-contract coverage** | `test_candidate_result.py::test_success_missing_required_evidence_rejected` |
| `test_24_valid_failed_candidate_result` | 1 | **Migrated shared-contract coverage** | `test_candidate_result.py::test_valid_success_and_failed_candidate_results` |
| `test_25_failed_result_missing_structured_error_or_having_fabricated_metrics` | 1 | **Migrated shared-contract coverage** | `test_candidate_result.py::test_failed_result_with_fabricated_evidence_or_missing_error_rejected`, `test_structured_error_allowlist_and_privacy_enforcement`, `test_structured_error_message_safety_guards` |
| `test_26_invalid_candidate_execution_status` | 1 | **Migrated shared-contract coverage** | `CandidateExecutionStatus` enum (`SUCCESS`/`FAILED`) enforced by Pydantic strict validation |
| `test_27_valid_judge_feedback` | 1 | **Deferred Member 3 ownership** | `JudgeFeedback` is owned by Member 3 and deferred per Phase 2.3–2.5 strict scope |
| `test_28_invalid_judge_verdict` | 1 | **Deferred Member 3 ownership** | Deferred to Member 3 (`JudgeVerdict`) |
| `test_29_fail_candidate_marked_eligible_rejected` | 1 | **Deferred Member 3 ownership** | Deferred to Member 3 (`JudgeFeedback` eligibility rules) |
| `test_30_inconclusive_candidate_marked_eligible_rejected` | 1 | **Deferred Member 3 ownership** | Deferred to Member 3 (`JudgeFeedback` eligibility rules) |
| `test_31_json_serialization_and_deserialization_round_trip` | 1 | **Migrated shared-contract coverage** | Covered across `test_experiment_request.py`, `test_metrics.py`, `test_artifacts.py`, `test_candidate_result.py` (`JudgeFeedback` deferred to Member 3) |
| `test_32_rejection_of_unknown_contract_fields` | 1 | **Migrated shared-contract coverage** | Covered across `ExperimentRequest` + `_StrictContractModel(extra="forbid")` on all shared models |
| `test_33_inconsistent_experiment_identifiers_across_nested_contracts` | 1 | **Migrated shared-contract coverage** | `test_contract_binding.py::test_cross_identity_mismatches_rejected_for_success_and_failed`, `test_migration_regressions.py::test_regression_d1_d2_artifact_uri_authority_and_cross_identity_rejected` |
| `test_34_synthetic_example_payload_validation` | 1 | **Migrated shared-contract coverage** | `test_contract_binding.py::test_docs_synthetic_examples_validate_and_bind` |
| `test_35_separation_of_development_and_restricted_evaluation_scopes` | 1 | **Migrated shared-contract coverage** | `test_candidate_result.py::test_restricted_final_evaluation_scope_rejected_everywhere`, `test_metrics.py::test_fold_index_scope_binding` (`JudgeFeedback` scope isolation deferred to M3) |
| `test_36_train_candidate_stub_raises_not_implemented` | 1 | **Trusted runtime responsibility (Member 1)** | `ml.trainer.train_candidate` and `ml.runtime.TrainingRuntimeContext` are Member 1 owned and excluded from Member 2 scope |
| `test_adv_a1_logistic_elasticnet_requires_non_null_l1_ratio_and_valid_solver_combo` | 1 | **Migrated shared-contract coverage** | `test_hyperparameters.py::test_a1_solver_penalty_regression`, `test_migration_regressions.py::test_regression_a1_solver_penalty_and_elasticnet_compatibility` (note: Agent requests exclude `elasticnet`/`l1_ratio` while general estimator validator preserves `A1`) |
| `test_adv_a2_invalid_n_jobs_rejected_for_tree_models` | 16 | **Migrated shared-contract coverage** | `test_hyperparameters.py::test_a2_invalid_n_jobs`, `test_migration_regressions.py::test_regression_a2_invalid_n_jobs_rejected_in_general_and_agent_layers` |
| `test_adv_a2_valid_bounded_n_jobs_accepted` | 1 | **Intentional architectural replacement** + **Migrated** | `test_hyperparameters.py::test_a2_valid_bounded_n_jobs` verifies general estimator & runtime `n_jobs in [1, 8]` while `ExperimentRequest` rejects Agent-supplied `n_jobs` per `M1-M2-007` |
| `test_adv_b1_identifier_whitespace_newline_trailing_dot_rejected` | 7 | **Migrated shared-contract coverage** | `test_validators.py::test_invalid_identifier`, `test_migration_regressions.py::test_regression_b1_identifier_whitespace_newline_trailing_dot_rejected` |
| `test_adv_b2_sha256_whitespace_and_newline_rejected` | 5 | **Migrated shared-contract coverage** | `test_validators.py::test_invalid_sha256`, `test_migration_regressions.py::test_regression_b2_sha256_whitespace_and_newline_rejected` |
| `test_adv_c_evaluation_protocol_compatibility_enforced` | 1 | **Migrated shared-contract coverage** + **Trusted runtime** | `test_migration_regressions.py::test_regression_c_unsupported_protocol_versions_rejected` (`TrainingRuntimeContext` owned by Member 1; policy binding tested via `_MockRuntimePolicy`) |
| `test_adv_d1_d2_artifact_uri_authority_and_cross_run_binding_rejected` | 1 | **Migrated shared-contract coverage** | `test_migration_regressions.py::test_regression_d1_d2_artifact_uri_authority_and_cross_identity_rejected` |
| `test_adv_e_metric_mathematical_consistency_and_undefined_checks` | 1 | **Migrated shared-contract coverage** | `test_migration_regressions.py::test_regression_e_metric_mathematical_consistency_and_undefined_checks`, `test_metrics.py::test_1e6_consistency_tolerance_enforced` (tolerance tightened `1e-4` -> `1e-6`) |
| `test_hardening_request_to_result_binding` | 1 | **Migrated shared-contract coverage** | `test_contract_binding.py::test_valid_full_contract_binding`, `test_type_aware_hyperparameter_equality_prevents_bool_int_and_int_float_aliasing`, `test_runtime_holdout_scoring_and_n_jobs_ceiling_enforced` |
| `test_hardening_candidate_to_judge_binding_and_dummy_exclusion` | 1 | **Deferred Member 3 ownership** + **Partial shared** | `dummy_prior` excluded from `OPTIMIZABLE_MODELS` (`test_constants.py::test_dummy_excluded_from_optimization`); `JudgeFeedback` binding deferred to Member 3 |
| `test_hardening_frozen_contract_immutability` | 1 | **Migrated shared-contract coverage** | `test_experiment_request.py::test_defensive_copy_and_nested_mutation_protection`, `test_boundary_revalidation_catches_model_construct_and_model_copy_bypasses` |
| `test_coordination_decision_matrix_counts_consistent` | 1 | **Documented handover disposition** | Governs Member 1's `reports/ml/phase2/decision_matrix.json`; Member 2 documents unresolved decisions in `docs/shared/runtime_enforcement.md` |

---

## 2. Summary Counts

- **Total Original Items Accounted For**: `120 / 120`
- **Migrated / Intentionally Evolved in `shared/`**: `113` items
- **Deferred to Member 3 Ownership (`JudgeFeedback` / Judge binding)**: `5` items (`test_27`..`test_30`, `test_hardening_candidate_to_judge_binding_and_dummy_exclusion`)
- **Trusted Runtime Responsibility (Member 1 `train_candidate()` stub)**: `1` item (`test_36`)
- **Handover Coordination Artifact Check**: `1` item (`test_coordination_decision_matrix_counts_consistent`)
