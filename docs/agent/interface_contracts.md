# Agent Interface Contracts (`agent/interfaces.py` & `agent/mock_contracts.py`)

---

## 1. Port Protocols (`agent/interfaces.py`)

```python
@runtime_checkable
class TrainerPort(Protocol):
    def train_candidate(self, request: ExperimentRequest) -> CandidateResult: ...

@runtime_checkable
class MockJudgePort(Protocol):
    def evaluate_candidate(self, request: MockJudgeRequest) -> MockJudgeFeedback: ...
```

- `TrainerPort` binds directly to authoritative V4 contracts (`ExperimentRequest`, `CandidateResult`) imported from `shared`.
- Future Member 1 adapter (`agent.adapters`, unimplemented in Phase 3–4) will bind `ml.runtime.TrainingRuntimeContext` and invoke `ml.trainer.train_candidate(request, runtime_context)`.
- `MockJudgePort` is intentionally isolated from `shared/schemas.py` and uses provisional mock-only types (`MockJudgeRequest`, `MockJudgeFeedback`) until Member 3 finalizes authoritative `JudgeRequest` / `JudgeFeedback` / `JudgeVerdict`.
- `reject_production_final_evaluation(*args, **kwargs)` raises `ProductionModeUnsupportedError` unconditionally.

---

## 2. Provisional Mock Judge & Execution Contracts (`agent/mock_contracts.py`)

- `MockJudgeRequest`: Carries `execution_mode="mock"`, `synthetic=True`, `final_evaluation_requested=False`, candidate identity, `optimization_score`, `cv_metrics`, `cv_summary`, `artifact_uri`, `provenance_sha256`, `warnings`.
- `MockJudgeFeedback`: Carries `execution_mode="mock"`, `synthetic=True`, `independent_production_approval=False`, `final_evaluation_performed=False`, `verdict` (`PASS`, `FAIL`, `INCONCLUSIVE`), and `MOCK_*` prefixed `mock_feedback_codes` (never claimed to match Member 3's authoritative codes).
- `MockExecutionResult`: Terminal output of `AgentController.run_single_candidate`, exposing `execution_status`, `trainer_status`, `trainer_invocation_count`, `judge_invocation_count`, `objective_value`, `production_approved=False`, `final_evaluation_performed=False`, `error_details`, and immutable `events`.
- `MockProvenanceProvider`: Mock-only protocol exposing `get_last_provenance(request)` so V4 complete-lineage verification runs cleanly without altering `shared.schemas.CandidateResult`.
