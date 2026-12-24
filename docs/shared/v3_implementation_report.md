# CKD Agent Loop — Phase 2.7 ML-Facing Shared Contract V3 Implementation Report (`M1-M2-017`)

**Verdict**: **READY FOR ML-FACING REVIEW** (with explicit pending Member 1 production runtime integration/estimator testing and explicit non-blocking Member 3 Judge contract deferral)

---

## 1. Executive Summary

Under bilateral decisions `M1-M2-015` and `M1-M2-016`, Member 2 implemented the agreed ML-facing V3 corrections in `C:\Projects\CKD-AGENT-LOOP` (`shared/`, `tests/shared/`, `docs/shared/`) without modifying any original reference archive/directory or implementing deferred Member 3 Judge policies.

All five Member 1 review findings (`M1-V2-001` through `M1-V2-005`) and all agreed `D01`–`D11` decisions have been implemented in authoritative contract code or allocated explicitly to the responsible runtime owner:

- **Member 1 Baseline (`M1_Contract_Handover_V1`)**: `120 passed in 1.37s` (`exit code 0`)
- **Complete M2 V3 Suite (`tests/shared`)**: `605 passed in 3.26s` (`exit code 0`, `0 failed`, `0 skipped`)
- **Dedicated V3 Adversarial Suite (`tests/shared/test_v3_adversarial.py`)**: `77 passed in 0.47s` (`exit code 0`, `0 failed`, `0 skipped`)
- **Unmodified 83-Test Original Independent Adversarial Retest (`M2_Independent_Audit_V1/audit_tests`)**: `82 passed, 1 failed in 1.43s` (`exit code 1`) — the single remaining failure is the expected schema-only Windows case-insensitive identifier collision check (`test_stage_c_case_insensitive_identifier_collision_risk_windows`), intentionally preserved as a runtime/Agent-registry enforcement requirement.
- **`pip check`**: `No broken requirements found.` (`exit code 0`)

---

## 2. M1-V2-001 through M1-V2-005 Resolution Table

| Finding ID | Original Problem | Implemented V3 Correction | Exact Code Locations | Verification Tests | Actual Result | Remaining Limitations |
|---|---|---|---|---|---|---|
| **M1-V2-001** | Partial resolved configuration accepted in production binding without enforcing complete fixed/tunable keys (`bootstrap`, `objective`, `device`, `random_state`, `tree_method`, `eval_metric`, `gamma=0`, `reg_alpha=0`, `class_weight`, `max_depth`). | Added Stage D keys (`bootstrap`, `objective`, `device`) in `shared/hyperparameters.py`, added `PRODUCTION_RESOLVED_KEYS`, and implemented `validate_production_resolved_hyperparameters()` + `validate_production_candidate_acceptance()`. | `shared/constants.py` (`PROTECTED_HYPERPARAMETERS`), `shared/hyperparameters.py` (`_RESOLVED_RUNTIME_PINNED`, `PRODUCTION_RESOLVED_KEYS`, `validate_resolved_hyperparameters`, `validate_production_resolved_hyperparameters`), `shared/schemas.py` (`validate_production_candidate_acceptance`) | `tests/shared/test_v3_production_binding.py`, `tests/shared/test_v3_adversarial.py` (`test_adv_v3_missing_production_fixed_or_tunable_param_rejected`, `test_adv_v3_contradictory_production_fixed_params_rejected`, `test_adv_v3_wrong_model_resolved_keys_rejected`) | **Passed** | Actual scikit-learn / XGBoost estimator construction & fit convergence remain Member 1 integration responsibility. |
| **M1-V2-002** | Production runtime allocation could implicitly rely on `DEFAULT_MAX_N_JOBS = 8`; production lineage did not bind explicit `trusted_n_jobs` (`2`) or explicit `trusted_development_patient_count`, nor enforce active attempt `<= 2`. | Added `MAX_GENERAL_ATTEMPT = 10_000`, `MAX_ACTIVE_CAMPAIGN_ATTEMPT = 2`, `INITIAL_TRUSTED_RUNTIME_N_JOBS = 2`, and `validate_production_candidate_acceptance()` requiring explicit `trusted_n_jobs` and `trusted_development_patient_count` (or on `runtime_context`), rejecting missing allocation, rejecting mismatched `n_jobs`, and binding every fold's patient total to `trusted_development_patient_count`. | `shared/constants.py`, `shared/schemas.py` (`validate_production_candidate_acceptance`), `shared/__init__.py` | `test_v3_production_candidate_acceptance_succeeds_for_all_models`, `test_adv_v3_missing_or_mismatched_trusted_n_jobs_never_defaults_to_8`, `test_adv_v3_missing_provenance_rejected_for_success_and_wrong_patient_total`, `test_adv_v3_active_attempt_bypass_canonical_json_and_failed_guard` | **Passed** | Real `TrainingRuntimeContext` and true patient-disjoint CV row verification remain Member 1 runtime responsibility. |
| **M1-V2-003** | Unbounded integer/float parameters (`attempt`, `min_samples_split`, `min_samples_leaf`, int `max_features`, `C`, XGBoost regularization weights) permitted `10**100` inputs. | Implemented Stage F approved project bounds across `validate_attempt`, `validate_model_hyperparameters`, `ExperimentRequest`, `CandidateResult`, `ArtifactManifest`, `ArtifactProvenance`, and `StructuredError`. | `shared/constants.py`, `shared/validators.py` (`validate_attempt`), `shared/hyperparameters.py` (`MAX_LOGISTIC_C`, `MAX_RF_MIN_SAMPLES_SPLIT`, `MAX_RF_MIN_SAMPLES_LEAF`, `MAX_RF_INT_MAX_FEATURES`, `MAX_XGB_REGULARIZATION_WEIGHT`, `validate_model_hyperparameters`) | `test_v3_exact_project_numerical_bounds`, `test_v3_general_vs_active_attempt_bounds`, plus original audit `test_stage_c_extreme_integer_overflow_rejected` and `test_stage_d_unbounded_hyperparameter_ints_rejected` | **Passed** | Active retry reservation and durable budget enforcement belong to the future Agent runtime. |
| **M1-V2-004** | Docs implied `os.replace` guarantees no-overwrite semantics and mixed-case ID collision on Windows NTFS lacked operational runtime controls; `StructuredError` string context lacked per-key semantic validation. | Corrected `docs/shared/artifact_provenance_spec.md`, `runtime_enforcement.md`, and `architectural_decisions_pending.md` (`os.replace` overwrites targets; must use exclusive creation + `casefold()` collision scan; Agent IDs lowercase ASCII). Strengthened `StructuredError._validate_safe_context` semantic regex/protocol checks across all 33 allowed keys. | `shared/schemas.py` (`StructuredError._validate_safe_context`), `docs/shared/artifact_provenance_spec.md`, `docs/shared/runtime_enforcement.md`, `docs/shared/runtime_responsibility_matrix.md` | `test_v3_structured_error_semantic_context_accepts_all_valid_keys`, `test_adv_v3_structured_error_semantic_context_violations` | **Passed** (original `test_stage_c_case_insensitive_identifier_collision_risk_windows` stays intentionally runtime-enforced) | NTFS casefold scanning, atomic storage creation, and producer exception sanitization remain runtime responsibilities. |
| **M1-V2-005** | `MetricsReport.brier_score` permitted `None` on non-empty evaluation slices, weakening probability evaluation completeness. | Made `MetricsReport.brier_score` required finite float in `[0.0, 1.0]` for all non-empty (`sample_count > 0`) evaluations, including single-class folds; also asserted in `validate_production_candidate_acceptance`. | `shared/schemas.py` (`MetricsReport.brier_score`, `MetricsReport._check_metric_range`, `validate_production_candidate_acceptance`) | `test_v3_brier_score_required_non_empty_including_single_class`, `test_adv_v3_brier_null_tamper_bypass_caught`, plus original audit `test_stage_e_brier_score_required_when_nonempty` | **Passed** | Member 3 Judge calibration acceptance gates remain pending Member 3 alignment. |

---

## 3. D01–D11 Architectural Decisions Summary

See `docs/shared/member1_decision_matrix.json` for full structured evidence per decision:
- **D01**: Initial trusted `n_jobs` = `2`; absolute schema ceiling = `32`; `DEFAULT_MAX_N_JOBS=8` never implicitly used in `validate_production_candidate_acceptance`.
- **D02**: Strict 3-domain hyperparameter separation (`validate_model_hyperparameters`, `validate_agent_hyperparameters`, `validate_resolved_hyperparameters` + `validate_production_resolved_hyperparameters`). `gamma=0`, `reg_alpha=0`, `bootstrap=True`, `random_state=42`, `tree_method="hist"`, `eval_metric="logloss"`, `objective="binary:logistic"`, `device="cpu"` fixed in production and excluded from Agent optimization.
- **D03**: Exact agreed project bounds (`attempt <= 10_000` general, `<= 2` active, LR `C <= 1_000_000`, `max_iter 50..100_000`, RF `min_samples_split <= 21_000`, `min_samples_leaf <= 10_500`, int `max_features <= 1_024`, XGB regularization/child/scale `<= 1_000_000`).
- **D04**: Non-empty `MetricsReport.brier_score` required finite in `[0.0, 1.0]` across pooled OOF, folds, and validation holdout (including single-class slices).
- **D05**: Non-circular artifact sequence (pipeline -> provenance -> hashes -> manifest) and atomic no-overwrite storage rules (`os.replace` alone is insufficient).
- **D06**: Portable mixed-case identifier schema preserved; new Agent IDs generated lowercase ASCII + `casefold()` collision checks by Agent registry & storage runtime.
- **D07**: `TransformedFeatureMetadata` permits overlap between `dropped_constant_features` and `missing_indicator_features` for authorized V2 predictors.
- **D08**: Explicit `trusted_development_patient_count` bound across every fold's `train_patient_count + eval_patient_count` at production acceptance.
- **D09**: `StructuredError.safe_context` semantic regex/protocol/enum checks strengthened across all 33 allowed keys without inventing unsupported codes.
- **D10**: `METRIC_ABS_TOLERANCE = 1e-6` preserved for mathematical consistency only (not champion ranking).
- **D11**: Member 3 non-blocking boundary (`JudgePort` documented with mock isolation only; zero authoritative Judge contracts in `shared/schemas.py`).

---

## 4. Non-Claims & Scope Confirmation

- No actual ML models were trained and no scikit-learn/XGBoost runtime compatibility is claimed.
- No restricted final evaluation datasets were accessed or searched.
- No production Trainer, artifact storage manager, Optuna loop, Agent controller, or Member 3 Judge implementation was created.
- No Git commit, push, merge, branch switch, PR, or Phase 3 work was performed.
- No original reference archives or extracted directories (`M1_Contract_Handover_V1`, `M2_Independent_Review_V1`, `M2_Independent_Audit_V1`, `M2_Shared_Contract_Review_V1.zip`, `M2_Shared_Contract_Review_V2.zip`, `M2_Independent_Audit_V1.zip`, `M2_Pre_Remediation_Backup_V1.zip`, `M2_Pre_V3_Backup_V1.zip`) were modified.
