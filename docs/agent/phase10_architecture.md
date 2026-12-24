# Phase 10 Architecture — Champion Selection and Immutable Freeze Foundation

## 1. Scope and Status

- **Module namespace**: `agent/selection/` and `agent/mocks/selection_judge.py`
- **CLI entry point**: `scripts/run_mock_selection.py`
- **Execution mode**: Strictly `mock` only; production mode fails closed (`ProductionModeUnsupportedError`)
- **Shared contract version**: V4 (`shared/schemas.py`, `schema_version = 1.0.0`, unchanged)
- **Registry schema version**: `1.3.0` (`SUPPORTED_MIGRATABLE_SCHEMA_VERSIONS = {"1.0.0", "1.1.0", "1.2.0", "1.3.0"}`)
- **Handover input schema version**: `DevelopmentHandoverPackage` `1.1.0`

> **Non-Production Boundary**: Phase 10 operates solely on synthetic mock evidence after permanent optimization closure. A frozen synthetic champion (`FrozenChampionRecord`) is **not** a production-approved model, **not** clinically approved, and **does not** authorize or execute final holdout evaluation.

## 2. Post-Optimization Workflow

```text
Completed Optimization (optimization_closed = True, BLOCKED states absent)
   │
   ▼
DevelopmentHandoverPackage v1.1.0
   │  verified via verify_development_handover_integrity(...)
   ▼
SelectionInputSnapshot (agent/selection/verification.py)
   │  binds baseline_summary, succeeded/failed candidate metrics,
   │  artifact_sha256, provenance_sha256, dataset/split/policy hashes
   ▼
SyntheticValidationFeedback Intake (agent/selection/repository.py)
   │  validated via SyntheticFeedbackAdapter -> NormalizedValidationEvidence
   │  atomic idempotent INSERT; conflict triggers blocked_integrity = 1
   ▼
Explicit SyntheticEvidenceSetRecord Closure (agent/selection/service.py)
   │  defines exact expected_experiment_ids (dummy_prior baseline excluded)
   ▼
Eligibility Evaluation & 6-Criterion Full-Precision Ranking
   │  evaluate_candidate_eligibility -> rank_eligible_candidates
   │  evaluate_selection_decision (6-level precedence)
   ▼
Atomic Immutable Freeze Transaction (persist_freeze_atomically)
   │  revalidates campaign, evidence set, selection, feedback, eligibility
   │  inside single SQLite BEGIN IMMEDIATE transaction
   ▼
FrozenChampionRecord + verify_freeze_integrity
   │  canonical UTF-8 sorted-key SHA-256 over all fields excluding freeze_digest
   ▼
STOP (zero Trainer reservations consumed; optimization remains closed)
```

## 3. Package Structure

| Module | Responsibility |
|---|---|
| `agent/selection/models.py` | Strict Pydantic v2 models (`SyntheticValidationFeedback`, `NormalizedValidationEvidence`, `ValidationFeedbackAdapter`, `SyntheticFeedbackAdapter`, `SyntheticEvidenceSetRecord`, `SelectionInputSnapshot`, `CandidateEligibilityDecision`, `RankedCandidateEntry`, `SelectionRationale`, `SelectionDecisionRecord`, `FrozenChampionRecord`, `SelectionStatusSummary`) and canonical SHA-256 helpers |
| `agent/selection/verification.py` | `build_verified_selection_snapshot` (consumes `DevelopmentHandoverPackage` v1.1.0 and registry outcomes) and `verify_freeze_integrity` |
| `agent/selection/eligibility.py` | Candidate/handover binding checks, pre-ingestion validation, `evaluate_candidate_eligibility` |
| `agent/selection/ranking.py` | Full-precision 6-criterion total ordering (`rank_eligible_candidates`, `build_selection_rationale`) |
| `agent/selection/selector.py` | Deterministic 6-level precedence evaluator (`evaluate_selection_decision`) |
| `agent/selection/freeze.py` | Pure builder for `FrozenChampionRecord` (`build_frozen_champion_record`) |
| `agent/selection/repository.py` | Transactional SQLite persistence (`SelectionRepository`) |
| `agent/selection/service.py` | Coordinated post-optimization orchestration (`SelectionService`) |
| `agent/mocks/selection_judge.py` | Deterministic synthetic fixture builder (`make_synthetic_validation_feedback`, `MockSelectionJudge`) |

## 4. Separation of Scientific vs Authorization Concerns

Phase 10 keeps the following concepts strictly separated across types and persistence tables:

1. **Successful development training**: `LogicalExperimentState.SUCCEEDED` in development CV.
2. **Valid development evidence**: Complete verified `DevelopmentHandoverPackage` v1.1.0 (`handover_ready_verified=True`).
3. **Validation feedback received**: Durable row in `synthetic_validation_feedback`.
4. **Validation verdict PASS**: `SyntheticEvaluationStatus.COMPLETED` + `SyntheticValidationVerdict.PASS` + `eligible_indication=True`.
5. **Candidate eligibility**: `CandidateEligibilityDecision.eligible=True` (excludes `dummy_prior`, failed training, mismatched artifacts/provenance/dataset/split/handover/policy, or out-of-set candidates).
6. **Candidate ranking**: Deterministic total order over eligible candidates only.
7. **Selection decision**: Durable `SelectionDecisionRecord` in `selection_decisions`.
8. **Synthetic champion freeze**: Durable single-row-per-campaign `FrozenChampionRecord` in `frozen_champions`.
9. **Final evaluation authorization / Final approval**: Strictly absent (`final_evaluation_authorized=False`, `final_evaluation_performed=False`, `production_approved=False`, `clinical_approved=False`).

## 5. Registry Schema v1.3.0 & Typed Errors

`agent/storage/sqlite_registry.py` upgrades `REGISTRY_SCHEMA_VERSION` from `"1.2.0"` to `"1.3.0"` while supporting transactional migration from `"1.0.0"`, `"1.1.0"`, and `"1.2.0"`. Four Phase 10 tables are added:

- `selection_evidence_sets`
- `synthetic_validation_feedback`
- `selection_decisions`
- `frozen_champions`

New typed exceptions in `agent/errors.py`:

- `SelectionError` (base)
- `SelectionHandoverError`
- `SelectionEvidenceError`
- `ChampionFreezeConflictError`
- `ChampionFreezeIntegrityError`
