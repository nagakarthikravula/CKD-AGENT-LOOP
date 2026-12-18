# Phase 10 Candidate Eligibility Policy

- **Policy constant**: `SELECTION_POLICY_VERSION = "phase10-selection-policy-1.0"`
- **Implementation**: `agent/selection/eligibility.py` (`evaluate_candidate_eligibility`, `validate_feedback_pre_ingestion`, `verify_feedback_matches_candidate_and_snapshot`)

## 1. Pre-Ingestion Feedback Checks

Before persisting incoming `SyntheticValidationFeedback` (`SelectionService.ingest_synthetic_feedback`):

1. `SelectionService` verifies the active `DevelopmentHandoverPackage` v1.1.0 against durable registry and Optuna state (`build_verified_selection_snapshot`).
2. Campaign must be permanently closed (`optimization_closed == True`), must not be integrity-blocked (`blocked_integrity == False`), and must have no unresolved execution recovery.
3. Adapter (`SyntheticFeedbackAdapter.normalize`) re-validates schema constraints, `synthetic == True`, and `feedback_evidence_digest`.
4. `feedback.campaign_id == snapshot.campaign_id`, `feedback.handover_digest == snapshot.handover_digest`, `feedback.dataset_fingerprint == snapshot.dataset_fingerprint`, `feedback.split_manifest_id == snapshot.split_manifest_id`, and `feedback.synthetic_validation_policy_version == snapshot.synthetic_validation_policy_version`.
5. `feedback.experiment_id` must exist in snapshot candidates; baseline `dummy_prior` cannot become champion-eligible.
6. Candidate `logical_state` must be `SUCCEEDED` and feedback `attempt`, `artifact_id`, `artifact_sha256`, and `provenance_sha256` must match the snapshot's persisted candidate evidence identically. Any mismatch raises `SelectionEvidenceError` before insertion.

## 2. Eligibility Rules per Candidate

`evaluate_candidate_eligibility` produces a deterministic `CandidateEligibilityDecision` with `evidence_state` in `CandidateEvidenceState`:

1. **Dummy baseline exclusion**: Any candidate with `category == ExperimentCategory.BASELINE` or `model_type == "dummy_prior"` is strictly ineligible (`eligible=False`, `reason_codes=("BASELINE_EXCLUDED_DUMMY_PRIOR",)`), regardless of any validation verdict.
2. **Closed evaluation-set membership**: If a closed `SyntheticEvidenceSetRecord` is present and excludes `candidate.experiment_id`, state is `NOT_IN_EVALUATION_SET` and `eligible=False`.
3. **Training & metric prerequisite**: Candidate must have `logical_state == LogicalExperimentState.SUCCEEDED` and finite `metrics.oof_auroc`.
4. **Missing feedback**: Without a matching `NormalizedValidationEvidence` row, state is `AWAITING_FEEDBACK` and `eligible=False` (or `BLOCKED_INTEGRITY` override if `campaign_blocked_integrity=True`).
5. **Identity/integrity conflict**: If normalized feedback has `synthetic == False` or any disagreement on `campaign_id`, `experiment_id`, `attempt`, `artifact_id`, `artifact_sha256`, `provenance_sha256`, `dataset_fingerprint`, `split_manifest_id`, `handover_digest`, or `policy_version`, state becomes `REJECTED_INTEGRITY`, `integrity_conflict=True`, `eligible=False`.
6. **Terminal evaluation status & verdict**: Eligibility requires ALL of:
   - `evaluation_status == SyntheticEvaluationStatus.COMPLETED`
   - `verdict == SyntheticValidationVerdict.PASS`
   - `eligible_indication is True`
   Any `FAIL`, `INCONCLUSIVE`, `FAILED`, `REJECTED`, `INTERRUPTED`, or non-`COMPLETED` `PASS` yields `eligible=False`.

## 3. Precedence Rules (`agent/selection/selector.py`)

`evaluate_selection_decision` applies six strict precedence levels:

1. `BLOCKED_INTEGRITY` (active `blocked_integrity` or any `integrity_conflict`)
2. `BLOCKED_INVALID_HANDOVER` (unresolved execution recovery)
3. `CHAMPION_ALREADY_FROZEN` (`existing_freeze_present=True`)
4. `PENDING_REQUIRED_EVIDENCE` (missing or unclosed `SyntheticEvidenceSetRecord`, or any expected candidate still in `AWAITING_FEEDBACK`)
5. `NO_ELIGIBLE_CHAMPION` (evidence set closed and all expected candidates evaluated, zero eligible candidates)
6. `CHAMPION_SELECTED` (one or more eligible candidates ranked deterministically; rank #1 selected)
