# Phase 2.6 Controlled Shared Contract Remediation Report

- **Milestone**: `M1-M2-013` (Remediating `M2_Independent_Audit_V1` findings against `M1-M2-007`)
- **Schema Version**: `1.0.0`
- **Repository**: `C:\Projects\CKD-AGENT-LOOP` (`feature/2-agent-loop` @ `910b0b9`, uncommitted)
- **Pre-Remediation Backup**: `C:\Projects\CKD_CONTRACT_REVIEW\M2_Pre_Remediation_Backup_V1.zip` (SHA-256: `41c20c8e43aee2b34d75cbc57f042d6c64a0bcb4cf1eaa4e373ebb82740edc50`)

---

## 1. Executive Remediation Verdict

**TECHNICAL REMEDIATION COMPLETE (Pending Member 1 & Member 3 Approvals)**

All confirmed blocking implementation defects supported by the agreed `M1-M2-007` architecture (`AUDIT-001`, `AUDIT-002`, `AUDIT-003`, `AUDIT-004`, `AUDIT-005`, `AUDIT-007`, `AUDIT-008` interoperability, `AUDIT-009`, `AUDIT-011`) and the 4 coverage gaps in `tests/shared/` have been corrected and verified (`477 passed, 0 failed, 0 skipped` in `2.50s`).

Per Phase 2.6 strict scope rules, **no unapproved policy restrictions** were silently introduced (`AUDIT-006` Windows case-insensitive identifiers, `AUDIT-008` arbitrary numeric upper bounds, `AUDIT-010` non-null `brier_score` / feature disjointness). When the unmodified 83-test independent adversarial suite is re-run, all 8 defect-reproduction tests now pass (`79 passed`), leaving only the **4 policy-dependent tests** failing (`AUDIT-006`, `AUDIT-008` bounds, `AUDIT-010`).

---

## 2. Complete `AUDIT-001` through `AUDIT-012` Disposition Summary

*(Machine-readable details in `docs/shared/finding_disposition_matrix.json`.)*

| ID | Classification | Correction Implemented | Affected Files / Functions | Regression Tests & Result | Required Approval & Final Disposition |
|---|---|---|---|---|---|
| **AUDIT-001** | Confirmed defect | Schema-level `resolved_hyperparameters` validates `n_jobs` up to `ABSOLUTE_MAX_N_JOBS` (`32`); active runtime ceiling enforced at binding boundary. | `shared/schemas.py` (`ArtifactProvenance._check_hyperparameters`, `CandidateResult._validate_result_invariants`, `validate_request_result_binding`, `validate_complete_candidate_lineage`) | `test_resolved_n_jobs_up_to_32_and_runtime_pinned_keys_accepted`, `test_runtime_n_jobs_ceilings_and_violations` (`2`, `8`, `16`, `32`) — **PASS** | M1 ceiling policy confirmation; **FIXED** |
| **AUDIT-002** | Confirmed defect | Added `validate_resolved_hyperparameters` supporting documented runtime-pinned keys (`random_state`, `tree_method`, `eval_metric`) without exposing them to Agent search; bound `random_state == request.random_seed`. | `shared/hyperparameters.py` (`_RESOLVED_RUNTIME_PINNED`, `validate_resolved_hyperparameters`), `shared/schemas.py` | `test_resolved_hyperparameters_validator_runtime_pinned_keys`, `test_resolved_random_state_bound_to_request_random_seed` — **PASS** | M1 allowlist sign-off; **FIXED (Allowlist Pending M1 Approval)** |
| **AUDIT-003** | Confirmed defect | Enforced `validation_metrics.calibration_summary.method == calibration_method` in `CandidateResult` and binding/revalidation. | `shared/schemas.py` (`CandidateResult._validate_result_invariants`, `validate_request_result_binding`) | `test_validation_metrics_calibration_mismatch_rejected` — **PASS** | None; **FIXED** |
| **AUDIT-004** | Confirmed defect | Enforced `train_sample_count + eval_sample_count == cv_metrics.sample_count` and uniform `train_patient_count + eval_patient_count` across all 5 folds. | `shared/schemas.py` (`CandidateResult._validate_result_invariants`), `tests/shared/conftest.py` | `test_fold_partition_sample_and_patient_consistency_enforced` — **PASS** | M1 confirmation; **FIXED** |
| **AUDIT-005** | Confirmed defect | Enforced `expected_calibration_error <= maximum_calibration_error + METRIC_ABS_TOLERANCE` on `CalibrationSummary`. | `shared/schemas.py` (`CalibrationSummary._check_ece_le_mce`) | `test_calibration_summary_ece_le_mce_boundaries` — **PASS** | None; **FIXED** |
| **AUDIT-006** | Policy-dependent | Preserved `[A-Za-z0-9][A-Za-z0-9._-]*`; documented Windows NTFS collision risk and specified `casefold()` uniqueness + atomic no-overwrite requirement for Member 1 runtime. | `docs/shared/architectural_decisions_pending.md`, `docs/shared/runtime_enforcement.md` | Original `test_stage_c_case_insensitive_identifier_collision_risk_windows` — **FAIL (Policy)** | M1/M2/M3 lowercase vs runtime uniqueness decision; **DEFERRED_POLICY_DECISION** |
| **AUDIT-007** | Confirmed defect | Enforced per-key scalar types across all `SAFE_ERROR_CONTEXT_KEYS`; blocked UNC paths, additional POSIX roots, colon secret markers, and embedded `patient_id`/`landmark_id` markers; kept producer sanitization mandatory. | `shared/schemas.py` (`_validate_safe_text`, `StructuredError._validate_safe_context`, `_SAFE_CONTEXT_*_KEYS`) | `test_structured_error_rejects_unc_colon_secrets_and_embedded_ids`, `test_structured_error_per_key_scalar_types_enforced` — **PASS** | M1 review of context key type constraints; **FIXED** |
| **AUDIT-008** | Interop defect + Policy bounds | Fixed `MappingProxyType` interoperability in `_copy_scalar_parameters` and `validate_requested_hyperparameters`; preserved unbounded domains and documented numeric upper-bound decision table. | `shared/hyperparameters.py`, `shared/validators.py`, `docs/shared/architectural_decisions_pending.md` | `test_mapping_proxy_interoperability` (**PASS**); original `test_stage_c_extreme_integer_overflow_rejected` & `test_stage_d_unbounded_hyperparameter_ints_rejected` (**FAIL — Policy**) | M1/M2 numeric upper-bound decision table; **INTEROPERABILITY_FIXED / BOUNDS_PENDING_POLICY** |
| **AUDIT-009** | Confirmed defect | Added `validate_complete_candidate_lineage` and `require_provenance=True` mode requiring `ArtifactProvenance` for `SUCCESS` while preserving `FAILED` with `provenance=None`. | `shared/schemas.py`, `shared/__init__.py` | `test_complete_lineage_requires_provenance_for_success_and_allows_none_for_failed` — **PASS** | M1/M3 boundary adoption; **FIXED** |
| **AUDIT-010** | Policy-dependent | Inspected M1 `metric_definitions.md`, `contracts_proposal.py`, and `dataset_and_evaluation_protocol.md`; preserved nullable `brier_score` and non-assumed feature disjointness pending M1 confirmation. | `docs/shared/architectural_decisions_pending.md` | Original `test_stage_e_brier_score_required_when_nonempty` — **FAIL (Policy)** | M1/M3 Brier & Phase 5 feature disjointness decision; **DEFERRED_POLICY_DECISION** |
| **AUDIT-011** | Confirmed defect | Replaced literal tab indentation on lines 50 and 53 of `shared/validators.py` with 8 spaces. | `shared/validators.py` | `tests/shared/test_validators.py` — **PASS** | None; **FIXED** |
| **AUDIT-012** | Pending approvals | Preserved pending status of `gamma`, resolved allowlist, artifact/provenance split, `1e-6` tolerance, error context policy, runtime storage, and Member 3 Judge scope. | `docs/shared/architectural_decisions_pending.md`, `docs/shared/runtime_enforcement.md` | Documented | M1 & M3 review checklists; **PENDING_TEAM_APPROVAL** |

---

## 3. Remaining Failures in Unmodified 83-Test Adversarial Suite (`4 Failed, 79 Passed`)

All 4 remaining failures in `docs/shared/original_adversarial_retest_results.txt` represent **unapproved policy assumptions** preserved unchanged per Phase 2.6 rules:
1. `audit_tests/test_audit_stage_c_request.py::test_stage_c_case_insensitive_identifier_collision_risk_windows` (`AUDIT-006`): Mixed-case portable IDs preserved to avoid breaking compatibility without M1/M2/M3 approval.
2. `audit_tests/test_audit_stage_c_request.py::test_stage_c_extreme_integer_overflow_rejected` (`AUDIT-008`): `attempt` upper bound pending M1/M2 policy table decision.
3. `audit_tests/test_audit_stage_d_hyperparameters.py::test_stage_d_unbounded_hyperparameter_ints_rejected` (`AUDIT-008`): General estimator upper bounds (`min_samples_split`, etc.) pending M1/M2 policy table decision.
4. `audit_tests/test_audit_stage_e_f_metrics_and_folds.py::test_stage_e_brier_score_required_when_nonempty` (`AUDIT-010`): `ml/contracts_proposal.py` allowed nullable `brier_score` and `M1-M2-007` did not tighten it; pending M1/M3 decision.
