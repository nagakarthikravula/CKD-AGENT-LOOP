# Phase 8 Empirical & Evaluation Isolation Policy

In alignment with M3-M2-006 constraints and Member 3's withheld validation separation:

1. **Optimization Objective Isolation**: Only pooled development OOF AUROC (`cv_metrics.auroc` with `evaluation_scope == "development_cv_oof"` and `fold_index is None`) may enter Optuna via `extract_valid_oof_auroc`.
2. **Forbidden Empirical Fields**: `agent/feedback/classifier.py` blocks any `FeedbackInput` containing:
   - `source == FeedbackSource.EXTERNAL_EVALUATION_FEEDBACK`
   - Populated `CandidateResult.validation_metrics`
   - Populated `PersistentExecutionResult.mock_judge_verdict` or `judge_invocation_count > 0`
   - Any external payload mapping/sequence carrying `validation_metrics`, `judge_verdict`, `mock_judge_feedback`, `restricted_metrics`, `final_evaluation`, `holdout_auroc`, `acceptance_gate`, `empirical_feedback`, or `production_approved`.
3. **Fail-Closed Enforcement**: Any such signal immediately classifies as `FeedbackCategory.UNAUTHORIZED_EVALUATION_FEEDBACK`, triggers `OrchestrationAction.BLOCK_INTEGRITY_FAILURE`, sets `campaigns.blocked_integrity = 1`, and halts optimization pending operator intervention.
4. **Non-Authoritative Boundary**: Mock Judge contracts remain disabled (`skip_mock_judge=True`) inside `AutonomousCampaignController`; `DevelopmentHandoverPackage` strictly carries `production_approved=False`, `champion_frozen=False`, `official_validation_performed=False`, `final_evaluation_authorized=False`, and `final_evaluation_performed=False`.
