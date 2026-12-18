# Finding `M2-P10-003` — Complete Immutable Freeze Identity Specification

## 1. Original Finding
- **Severity**: MEDIUM
- **Description**: V1 `persist_freeze_atomically()` relied on a manually maintained `same_immutable_core` field subset comparison that omitted critical scientific/protocol/lineage fields such as `decision_threshold`, `evaluation_protocol_version`, `training_protocol_version`, `baseline_attempt`, `baseline_artifact_id`, `baseline_artifact_sha256`, and plan/evidence-set/selection digests, allowing a changed freeze candidate to be misclassified as an identical replay.

## 2. Reproduction Evidence (Against V1 Baseline)
Against V1 `persist_freeze_atomically()`, passing a modified `FrozenChampionRecord` with `evaluation_protocol_version = "v2-sgkf5-dev-99.0"` returned `(prior, False)` (`omitted_evaluation_protocol_version_classified_as_identical_replay = true`) with no conflict error.

## 3. Root Cause & Source Locations
- `agent/selection/models.py` (`FrozenChampionRecord`)
- `agent/selection/freeze.py` (`build_frozen_champion_record`)
- `agent/selection/repository.py` (`persist_freeze_atomically`)
- `agent/selection/verification.py` (`verify_freeze_integrity`)

## 4. Implemented Correction
1. **Explicit `ImmutableFreezeIntent` (`FREEZE_INTENT_SCHEMA_VERSION = "1.0.0"`)**:
   Captures **all** semantic, scientific, policy, lineage, and non-approval security fields:
   - `freeze_intent_schema_version`, `freeze_schema_version`, `campaign_id`
   - `execution_mode`, `synthetic`, `production_approved`, `clinical_approved`, `final_evaluation_performed`, `final_evaluation_authorized`
   - `closure_id`, `handover_package_id`, `handover_digest`
   - `evaluation_plan_id`, `plan_digest`, `evidence_set_id`, `evidence_set_digest`
   - `selection_id`, `selection_digest`, `selection_policy_version`, `synthetic_validation_policy_version`
   - `evaluation_protocol_version`, `training_protocol_version`, `dataset_fingerprint`, `split_manifest_id`, `decision_threshold`
   - Champion lineage: `selected_experiment_id`, `selected_model_type`, `selected_attempt`, `selected_experiment_signature`, `selected_artifact_id`, `artifact_sha256`, `provenance_sha256`, `validation_eval_id`, `feedback_evidence_digest`, `rationale_digest`
   - Complete baseline lineage: `baseline_experiment_id`, `baseline_model_type`, `baseline_attempt`, `baseline_experiment_signature`, `baseline_artifact_id`, `baseline_artifact_sha256`, `baseline_provenance_sha256`
2. **Preimage Separation (`Intent` vs `Persisted Record`)**:
   - **Immutable Freeze Intent Preimage**: Canonical UTF-8 sorted-key JSON of `ImmutableFreezeIntent` (excludes only persisted record instance timestamp `frozen_at_utc` and complete `freeze_digest`); hashes to `freeze_intent_digest`, and deterministically derives `freeze_id = f"freeze-{freeze_intent_digest[:16]}"`.
   - **Complete Persisted Record Preimage**: Canonical UTF-8 sorted-key JSON of **all** `FrozenChampionRecord` fields excluding only `freeze_digest` (`compute_freeze_digest`); binds `freeze_intent_digest` AND `frozen_at_utc`.
3. **Fail-Closed Replay & Stored Corruption Rejection**:
   - `persist_freeze_atomically()` re-validates persisted `prior` integrity (`freeze_intent_digest` + `freeze_digest`); corrupted persisted rows are never returned as valid replays (`ChampionFreezeIntegrityError` + `CORRUPTED_FREEZE_RECORD_DETECTED` block).
   - Valid replays compare full `ImmutableFreezeIntent.from_frozen_record(prior) == ImmutableFreezeIntent.from_frozen_record(candidate)` + `freeze_intent_digest` + `freeze_id` — eliminating partial manual lists.

## 5. Tests Added
- `tests/agent/test_phase10_remediation_selection_freeze.py::test_p10_003_complete_freeze_intent_mutating_every_immutable_field_rejected_as_conflict` (mutates 24 distinct immutable fields + timestamp-only identical replay check)
- `tests/agent/test_phase10_remediation_selection_freeze.py::test_p10_003_corrupted_stored_freeze_record_never_returned_as_valid_replay`
- Preserved complete field tampering suite in `tests/agent/test_phase10_freeze.py`.

## 6. Remaining Limitations
- `freeze_intent_digest` and `freeze_digest` establish internal canonical SHA-256 integrity, not independent external cryptographic signing.

## 7. Final Disposition
**RESOLVED AND VERIFIED**
