# Phase 10 V2 Acceptance & Remediation Report

- **Assignment**: CKD Agent Loop — Phase 10 Targeted Remediation (`M2-P10-001` through `M2-P10-004`)
- **Milestone Status**: Ready for Phase 10 Acceptance Review
- **Repository**: `C:\Projects\CKD-AGENT-LOOP` (`feature/2-agent-loop` @ `910b0b9`, uncommitted)
- **Registry Schema Version**: `1.4.0`
- **Handover Schema Version**: `1.1.0`
- **Shared Contract Schema Version**: `1.0.0` (V4 `shared/schemas.py` unchanged, SHA-256 `6f63dd3eef4cd694f79614033c842f427f22dd2555275482ce37602468c99`)

## 1. Pre-Remediation Baseline & Backup
- Verified `M2_Agent_Phase10_V1.zip` (`566,674` bytes, `223` entries, `222` verified payload SHA-256s, SHA-256 `8bfa9d519c102bc4ce657cda6274c88cc5a84eb3e85dbbdc8e3e913cb354fff3`, `0` duplicates/collisions/symlinks/unsafe paths) and `850 passed in 763.37s` on isolated extraction.
- Created pre-remediation source backup at `C:\Projects\CKD_CONTRACT_REVIEW\M2_Pre_Phase10_Remediation_Backup_V1.zip` (`566,527` bytes, `223` entries, SHA-256 `734b234976cbf6c7f720e8954cf326854543de8d96ae2de7ba9aec71db22812b`).
- Independently reproduced all four V1 findings (`M2-P10-001` through `M2-P10-004`) prior to editing source.

## 2. Finding Dispositions
- **`M2-P10-001` (RESOLVED AND VERIFIED)**: Enforced immutable `ExpectedEvaluationPlan` persistence (`expected_evaluation_plans` in registry schema `v1.4.0`) strictly prior to empirical feedback and evidence closure. Removed adaptive post-feedback membership selection (`tests/agent/test_phase10_remediation_plan.py`).
- **`M2-P10-002` (RESOLVED AND VERIFIED)**: Enforced in-transaction re-verification of campaign state, unresolved attempts, `ExpectedEvaluationPlan`, closed `SyntheticEvidenceSetRecord`, and recomputed `SelectionDecisionRecord` inside one SQLite `BEGIN IMMEDIATE` write lock (`tests/agent/test_phase10_remediation_selection_freeze.py::test_p10_002_*`).
- **`M2-P10-003` (RESOLVED AND VERIFIED)**: Replaced partial manual `same_immutable_core` checks with canonical `ImmutableFreezeIntent` (`FREEZE_INTENT_SCHEMA_VERSION = "1.0.0"`) covering all champion, complete baseline, protocol, policy, threshold, plan, evidence-set, selection, and synthetic non-approval fields, plus stored corruption rejection (`tests/agent/test_phase10_remediation_selection_freeze.py::test_p10_003_*`).
- **`M2-P10-004` (RESOLVED AND VERIFIED)**: Committed durable `campaigns.blocked_integrity = 1` + `SELECTION_CONFLICT_INTEGRITY_BLOCK` event inside `persist_selection_decision_idempotently` before raising `IntegrityIncidentError` post-commit, preserving the original decision and failing closed on persistence uncertainty (`tests/agent/test_phase10_remediation_selection_freeze.py::test_p10_004_*`).

## 3. Existing Test Modification Log (Section 34)
No existing tests were removed (`0` removed). Necessary updates due to mandatory pre-feedback plan creation and complete V2 `FrozenChampionRecord` lineage fields:
1. `tests/agent/test_phase10_contracts.py::test_frozen_champion_contract_rejects_production_or_clinical_approval_and_wrong_threshold`: Populated complete V2 `FrozenChampionRecord` lineage fields (`baseline_attempt`, `baseline_artifact_id`, `baseline_artifact_sha256`, `evaluation_plan_id`, `plan_digest`, `evidence_set_id`, `evidence_set_digest`, `selection_digest`, `closure_id`, `selected_experiment_signature`, `freeze_intent_digest`). Non-approval & threshold invariants preserved.
2. `tests/agent/test_phase10_eligibility.py` (`test_eligibility_outcomes_across_verdicts_and_dummy_baseline`, `test_eligibility_detects_all_identity_and_provenance_mismatches`, `test_eligibility_handles_missing_feedback_and_not_in_closed_set`, `test_identical_and_conflicting_feedback_replay_in_repository`, `test_selection_operations_reject_unclosed_campaign_and_do_not_reopen_optimization`): Passed fixed `ExpectedEvaluationPlan` to eligibility helpers / `create_evaluation_plan` prior to feedback. Preserved all verdict, mismatch, conflict-block, and non-reopening invariants.
3. `tests/agent/test_phase10_ranking.py::test_selection_never_picks_higher_auroc_ineligible_fail_over_lower_auroc_pass`: Passed fixed `ExpectedEvaluationPlan` to `evaluate_selection_decision`. Ranking invariant preserved verbatim.
4. `tests/agent/test_phase10_selection.py` (`test_selection_pending_when_evidence_set_open_or_feedback_missing`, `test_selection_no_eligible_champion_when_all_evaluated_candidates_fail_or_inconclusive`, `test_selection_champion_selected_idempotent_across_replays_and_consumes_zero_trainer_budget`, `test_selection_precedence_hierarchy_orders_integrity_recovery_frozen_and_pending`): Fixed plan first and verified missing feedback now blocks `close_synthetic_evidence_set` while keeping selection `PENDING_REQUIRED_EVIDENCE`.
5. `tests/agent/test_phase10_freeze.py` (`test_freeze_rejects_missing_evidence_or_no_eligible_champion`, `test_freeze_persists_atomically_is_idempotent_and_rejects_conflicting_overwrite`, `test_freeze_integrity_rejects_mutating_every_field_and_malformed_digests`): Fixed plan in helper and signed conflicting freeze candidate's `freeze_intent_digest` / `freeze_digest` cleanly so conflict path vs corruption path remain cleanly tested.
6. `tests/agent/test_phase10_concurrency.py` (all 3 tests): Created `ExpectedEvaluationPlan` before concurrent feedback/freeze barrier execution.
7. `tests/agent/test_phase10_recovery.py` (`test_migration_to_v1_4_preserves_existing_records_and_supports_rollback[1.0.0..1.3.0]`, `test_historical_v1_3_phase10_records_do_not_fabricate_plan_and_fail_closed`, `test_recovery_across_all_phase10_crash_windows`): Extended parameterized migration tests through `1.3.0 -> 1.4.0`, added historical planless record safety test, and added crash window 0 before plan fixation.
8. `tests/agent/test_phase10_integration.py` (Demos A–G): Created `ExpectedEvaluationPlan` before feedback; Demo D now asserts closure refusal on incomplete feedback + `PENDING_REQUIRED_EVIDENCE`; Demo G exercises CLI `create-evaluation-plan --max-candidates 1` workflow.

## 4. Regression Summary & Non-Production Confirmation
- `pip check`: `exit code 0`
- M1 baseline: `120 passed` (`exit code 0`)
- Shared V4: `619 passed` (`exit code 0`)
- Agent Phases 3–9: `189 passed` (`exit code 0`)
- Phase 10 Core + Remediation: `61 passed` (`44` + `17`, `exit code 0`)
- Complete Repository Suite: `869 passed, 0 failed, 0 skipped` (`exit code 0`)
- Synthetic JSON examples added under `docs/agent/examples/phase10_*.json` (`9` artifacts covering Sections 38 requirements).
- Final fresh-extraction verification on `M2_Agent_Phase10_V2.zip` is documented in the standalone acceptance report `C:\Projects\CKD_CONTRACT_REVIEW\M2_Phase10_Acceptance_Report.md`.
