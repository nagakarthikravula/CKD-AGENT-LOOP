# Finding `M2-P10-001` — Immutable Expected Evaluation Plan

## 1. Original Finding
- **Severity**: HIGH
- **Description**: V1 allowed `ingest_synthetic_feedback()` to persist empirical verdicts without an existing immutable expected evaluation plan, and `close_synthetic_evidence_set()` allowed callers to supply a reduced candidate subset (`expected_experiment_ids`) after observing synthetic `FAIL` verdicts.

## 2. Reproduction Evidence (Against V1 Baseline)
Independent execution against untouched V1 (`M2_Agent_Phase10_V1.zip` baseline) confirmed:
- Ingested `FAIL` feedback on candidate 1 and `PASS` feedback on candidate 2 with no plan row present (`feedback_ingested_without_plan = true`).
- Passed caller subset `[cand2]` to `close_synthetic_evidence_set()`, dropping `cand1`, yielding `CHAMPION_SELECTED` on `cand2`.

## 3. Root Cause & Source Locations
- `agent/selection/models.py`: Lacked `ExpectedEvaluationPlan` and explicit pre-feedback plan lifecycle states.
- `agent/storage/sqlite_registry.py`: Schema `1.3.0` lacked `expected_evaluation_plans` (`UNIQUE (campaign_id)`).
- `agent/selection/service.py` (`ingest_synthetic_feedback`, `close_synthetic_evidence_set`) and `agent/selection/repository.py` (`ingest_feedback_idempotently`, `upsert_evidence_set`): Did not require a fixed immutable plan prior to feedback ingestion or derive closure membership exclusively from it.
- `agent/selection/eligibility.py` (`validate_feedback_pre_ingestion`) and `scripts/run_mock_selection.py`.

## 4. Implemented Correction
1. **Schema Migration `1.3.0` -> `1.4.0`**: Added `expected_evaluation_plans` table (`plan_id PK`, `campaign_id UNIQUE REFERENCES campaigns(campaign_id)`, handover/closure/dataset/split/policy/membership hashes, `expected_experiment_ids_json`, `plan_digest`). Historical `1.3.0` records without an evaluation plan are preserved cleanly without fabricating plans and cannot be certified under v1.4.0 (`has_legacy_phase10_records_without_plan`).
2. **Contract Models**: Added `PlanLifecycleState` (`PLAN_NOT_CREATED`, `PLAN_FIXED`, `EVIDENCE_COLLECTING`, `EVIDENCE_COMPLETE`, `EVIDENCE_CLOSED`, `SELECTION_RECORDED`, `CHAMPION_FROZEN`), `PlannedCandidateBinding`, and `ExpectedEvaluationPlan` (`EVALUATION_PLAN_SCHEMA_VERSION = "1.0.0"`, `EVALUATION_MEMBERSHIP_POLICY_VERSION = "phase10-mock-eval-membership-1.0"`).
3. **Pre-Feedback Plan Fixation (`SelectionService.create_evaluation_plan`)**: Verifies permanent closure, handover integrity, non-blocked integrity, and valid `SUCCEEDED` `dummy_prior` baseline; selects expected optimized candidates solely from development evidence (never empirical PASS/FAIL/INCONCLUSIVE verdicts); binds optional `candidate_limit` and `require_baseline_validation_feedback`; persists atomically via `persist_evaluation_plan_atomically`. Conflicting plan replays (including alternate `plan_id`) preserve the original plan, commit `campaigns.blocked_integrity = 1` + `PLAN_CONFLICT_INTEGRITY_BLOCK`, and raise `IntegrityIncidentError`.
4. **Feedback & Closure Enforcement**: `validate_feedback_pre_ingestion` and `ingest_feedback_idempotently` reject any feedback prior to `PLAN_FIXED`, outside `plan.expected_experiment_ids`, or with mismatched attempt/artifact/provenance/handover/policy. `close_synthetic_evidence_set` treats optional caller `expected_experiment_ids` strictly as an equality assertion (blocking campaign integrity if altered post-feedback) and requires complete feedback inside SQLite before closing.
5. **CLI Alignment**: `scripts/run_mock_selection.py` exposes `create-evaluation-plan` and runs plan fixation before feedback in `demo`.

## 5. Tests Added
17 adversarial tests in `tests/agent/test_phase10_remediation_plan.py` covering pre-plan feedback rejection, deterministic creation, identical/conflicting replay, alternate `plan_id` bypass prevention, post-feedback membership mutation, unplanned candidate feedback, artifact/handover mismatches, required baseline missing vs completed (with `dummy_prior` always champion-excluded), reduced/expanded subsets, verdict-independent completeness, restart recovery, concurrent conflicting plan creation, and zero additional Trainer reservations.

## 6. Remaining Limitations
- `ExpectedEvaluationPlan` uses mock membership policies (`EVALUATION_MEMBERSHIP_POLICY_VERSION`); authoritative Member 3 Judge shortlist/budget policies remain outside Phase 10.
- SHA-256 plan digests provide structural integrity checking, not cryptographic authentication of an external Judge service.

## 7. Final Disposition
**RESOLVED AND VERIFIED**
